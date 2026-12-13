import ctypes
import math
import os
import time
import tkinter as tk
import webbrowser
from bisect import bisect_right
from tkinter import ttk, filedialog, messagebox, simpledialog

import pymupdf
from PIL import Image, ImageTk

from config_utils import load_config, save_config
from image_processing import RenderOptions
from pdf_state import PdfTabState

MARGIN = 14                      # Rand um die Seiten (px)
GAP = 12                         # Abstand zwischen Seiten (px)
ZOOM_MIN = 0.2
ZOOM_MAX = 4.0
MAX_PAGE_PIXELS = 30_000_000     # Obergrenze je gerenderter Seite (schützt den RAM)
PREFETCH_PX = 300                # so weit über den sichtbaren Bereich hinaus rendern
SETTLE_MS = 130                  # Ruhezeit nach Pinch/Strg+Wheel, dann scharf rendern

PALETTES = {
    False: dict(
        bar_bg="#f3f3f3", fg="#111111", muted="#555555", entry_bg="#ffffff",
        border="#cccccc", canvas_bg="#525659", page_bg="#ffffff", accent="#4a6fa5",
        hover="#e0e0e0", tab_bg="#e4e4e4", tab_active="#ffffff", bad="#c0392b",
    ),
    True: dict(
        bar_bg="#17181a", fg="#dcdde1", muted="#7c818b", entry_bg="#1f2023",
        border="#2a2c30", canvas_bg="#0c0d0f", page_bg="#121315", accent="#5b7083",
        hover="#26282c", tab_bg="#0f1012", tab_active="#1d1e21", bad="#e57373",
    ),
}

HIT_COLOR = "#ffe600"
HIT_CURRENT = "#ff8a00"


class PdfReader:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("PDF Reader")
        self.root.geometry("1150x820")
        self.root.minsize(700, 500)

        self.config = load_config()
        self.last_dir = self.config.get("last_dir", os.path.expanduser("~"))
        self.dark = bool(self.config.get("dark", False))
        self.dark_var = tk.BooleanVar(value=self.dark)
        self.ext_links_var = tk.StringVar(value=self.config.get("external_links", "ask"))

        self.px_per_pt = max(0.5, self.root.winfo_fpixels("1i") / 72.0)

        self.tabs = {}
        self.active_tab_id = None
        self.fullscreen = False
        # Layout der aktuell angezeigten Datei
        self.tops = []
        self.widths = []
        self.heights = []
        self.total_w = 1
        self.total_h = 1
        self.scale = 1.0

        # Auf der Canvas vorhandene Seiten: pno -> dict
        self.shown = {}

        self._zooming = False
        self._settle_job = None
        self._render_job = None
        self._resize_job = None
        self._prefetch_job = None
        self._prefetch_queue = []
        self._scroll_acc_x = 0.0
        self._scroll_acc_y = 0.0
        self._press = None
        self._dragged = False
        self._cursor = ""
        self._hint_id = None

        self._buttons = []
        self._labels = []
        self._entries = []

        self._build_ui()
        self._bind_events()
        self._apply_theme()
        self._draw_hint()

    # ------------------------------------------------------------------ UI

    def _build_ui(self):
        self.style = ttk.Style(self.root)
        self.style.theme_use("clam")

        self.toolbar = tk.Frame(self.root, bd=0)
        self.toolbar.pack(side=tk.TOP, fill=tk.X)

        def button(text, command, **kw):
            b = tk.Button(self.toolbar, text=text, command=command, relief=tk.FLAT, bd=0,
                          padx=8, pady=3, takefocus=0, **kw)
            self._buttons.append(b)
            return b

        def label(text, **kw):
            lb = tk.Label(self.toolbar, text=text, **kw)
            self._labels.append(lb)
            return lb

        def entry(**kw):
            e = tk.Entry(self.toolbar, relief=tk.FLAT, bd=2, **kw)
            self._entries.append(e)
            return e

        # --- links
        self.menu_btn = tk.Menubutton(self.toolbar, text="☰", relief=tk.FLAT, bd=0, padx=8, pady=3,
                                      font=("Segoe UI", 11, "bold"), takefocus=0)
        self._buttons.append(self.menu_btn)
        self.menu_btn.pack(side=tk.LEFT, padx=(4, 2))
        self.main_menu = tk.Menu(self.menu_btn, tearoff=0)
        self.menu_btn.config(menu=self.main_menu)
        self._build_main_menu()

        button("Öffnen", self.open_files).pack(side=tk.LEFT)
        self.back_btn = button("↩", self.go_back)
        self.back_btn.pack(side=tk.LEFT)

        self.page_var = tk.StringVar(value="0")
        self.page_entry = entry(textvariable=self.page_var, width=5, justify="center")
        self.page_entry.pack(side=tk.LEFT, padx=(10, 2))
        self.page_entry.bind("<Return>", self.jump_to_entered_page)
        self.total_lbl = label("/ 0")
        self.total_lbl.pack(side=tk.LEFT, padx=(0, 10))

        button("−", lambda: self.zoom_step(1 / 1.2)).pack(side=tk.LEFT)
        self.zoom_lbl = label("100%", width=5)
        self.zoom_lbl.pack(side=tk.LEFT)
        button("+", lambda: self.zoom_step(1.2)).pack(side=tk.LEFT)
        button("◐ Dark", self.toggle_dark).pack(side=tk.LEFT, padx=(10, 0))
        button("⛶", self.toggle_fullscreen).pack(side=tk.LEFT, padx=(4, 0))

        # --- rechts (von außen nach innen packen)
        button("▼", lambda: self.find_next(1)).pack(side=tk.RIGHT, padx=(0, 4))
        button("▲", lambda: self.find_next(-1)).pack(side=tk.RIGHT)
        self.count_lbl = label("", width=20, anchor="e")
        self.count_lbl.pack(side=tk.RIGHT, padx=(0, 4))
        self.search_var = tk.StringVar()
        self.search_entry = entry(textvariable=self.search_var, width=22)
        self.search_entry.pack(side=tk.RIGHT, padx=4)
        self.search_entry.bind("<Return>", lambda e: self._on_search_enter(e, 1))
        self.search_entry.bind("<Shift-Return>", lambda e: self._on_search_enter(e, -1))
        self.search_entry.bind("<Escape>", lambda _e: self._leave_entry())
        label("Suche:").pack(side=tk.RIGHT)

        # --- Tabs
        self.notebook = ttk.Notebook(self.root)
        self.notebook.bind("<<NotebookTabChanged>>", self.on_tab_changed)
        self.notebook.bind("<Button-1>", self._on_tab_click)
        self.notebook.bind("<Button-2>", self._on_tab_middle_click)

        # --- Viewer
        self.viewer_frame = tk.Frame(self.root)
        self.viewer_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        self.canvas = tk.Canvas(self.viewer_frame, highlightthickness=0, takefocus=1,
                                yscrollincrement=1, xscrollincrement=1)
        self.v_scroll = ttk.Scrollbar(self.viewer_frame, orient=tk.VERTICAL, command=self.canvas.yview)
        self.h_scroll = ttk.Scrollbar(self.viewer_frame, orient=tk.HORIZONTAL, command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self._on_yscroll, xscrollcommand=self.h_scroll.set)
        self.v_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.h_scroll.pack(side=tk.BOTTOM, fill=tk.X)
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.ctx = tk.Menu(self.root, tearoff=0)

    def _build_main_menu(self):
        m = self.main_menu
        m.add_command(label="PDF öffnen…   Strg+O", command=self.open_files)
        m.add_command(label="Tab schließen   Strg+W", command=self.close_current_tab)
        m.add_command(label="Nächster PDF-Tab   Strg+Alt+→", command=lambda: self.cycle_tab(1))
        m.add_command(label="Vorheriger PDF-Tab   Strg+Alt+←", command=lambda: self.cycle_tab(-1))
        m.add_command(label="Nächstes PDF im Ordner   Strg+Alt+Bild↓",
                      command=lambda: self.open_adjacent_pdf(1))
        m.add_command(label="Vorheriges PDF im Ordner   Strg+Alt+Bild↑",
                      command=lambda: self.open_adjacent_pdf(-1))
        m.add_command(label="Vorherige Seite   Strg+←", command=self.prev_page)
        m.add_command(label="Nächste Seite   Strg+→", command=self.next_page)
        m.add_separator()
        m.add_checkbutton(label="Dark Mode   D", variable=self.dark_var,
                          command=lambda: self.set_dark(self.dark_var.get()))
        m.add_command(label="Seitenbreite anpassen   Strg+0", command=self.fit_width)
        m.add_command(label="Originalgröße 100 %   Strg+1", command=lambda: self.zoom_to(1.0))
        m.add_separator()
        m.add_command(label="Zurück nach Link-Sprung   Alt+←", command=self.go_back)
        m.add_separator()
        m.add_radiobutton(label="Externe Links: vorher nachfragen", variable=self.ext_links_var,
                          value="ask", command=self._save_prefs)
        m.add_radiobutton(label="Externe Links: direkt öffnen", variable=self.ext_links_var,
                          value="open", command=self._save_prefs)
        m.add_separator()
        m.add_command(label="Beenden", command=self.root.quit)

    def _apply_theme(self):
        p = PALETTES[self.dark]
        self.pal = p
        self._set_windows_dark_titlebar(self.dark)

        self.root.config(bg=p["bar_bg"])
        self.toolbar.config(bg=p["bar_bg"])
        for lb in self._labels:
            lb.config(bg=p["bar_bg"], fg=p["fg"])
        self.zoom_lbl.config(fg=p["muted"])
        for b in self._buttons:
            b.config(bg=p["bar_bg"], fg=p["fg"], activebackground=p["hover"], activeforeground=p["fg"])
        for e in self._entries:
            e.config(bg=p["entry_bg"], fg=p["fg"], insertbackground=p["fg"], highlightthickness=1,
                     highlightbackground=p["border"], highlightcolor=p["accent"],
                     disabledbackground=p["entry_bg"])
        for menu in (self.main_menu, self.ctx):
            menu.config(bg=p["bar_bg"], fg=p["fg"], activebackground=p["hover"],
                        activeforeground=p["fg"], selectcolor=p["accent"])

        self.canvas.config(bg=p["canvas_bg"])
        self.viewer_frame.config(bg=p["canvas_bg"])

        st = self.style
        st.layout("TNotebook.client", [])
        st.configure("TNotebook", background=p["tab_bg"], borderwidth=0,
                     lightcolor=p["tab_bg"], darkcolor=p["tab_bg"], bordercolor=p["tab_bg"])
        st.configure("TNotebook.Tab", background=p["tab_bg"], foreground=p["muted"],
                     padding=[10, 4], borderwidth=0, focuscolor=p["tab_active"],
                     lightcolor=p["tab_bg"], darkcolor=p["tab_bg"], bordercolor=p["tab_bg"])
        st.map("TNotebook.Tab",
               background=[("selected", p["tab_active"]), ("active", p["hover"])],
               foreground=[("selected", p["fg"]), ("active", p["fg"])],
               lightcolor=[("selected", p["tab_active"]), ("active", p["hover"])],
               darkcolor=[("selected", p["tab_active"]), ("active", p["hover"])],
               bordercolor=[("selected", p["tab_active"]), ("active", p["hover"])])


        if self._hint_id:
            self.canvas.itemconfig(self._hint_id, fill=p["muted"])

    def _set_windows_dark_titlebar(self, dark: bool):
        try:
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            value = ctypes.c_int(1 if dark else 0)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
        except Exception:
            pass

    def _draw_hint(self):
        if self.tabs:
            return
        self.canvas.delete("all")
        self._hint_id = self.canvas.create_text(
            max(200, self.canvas.winfo_width()) // 2, max(200, self.canvas.winfo_height()) // 2,
            text="PDF öffnen mit Strg+O", fill=self.pal["muted"], font=("Segoe UI", 14),
        )

    # -------------------------------------------------------------- events

    def _bind_events(self):
        r = self.root
        r.bind("<Control-o>", lambda _e: self.open_files())
        r.bind("<Control-w>", lambda _e: self.close_current_tab())
        r.bind("<Control-Tab>", lambda _e: self.cycle_tab(1))
        r.bind("<Control-Shift-Tab>", lambda _e: self.cycle_tab(-1))
        r.bind("<Control-ISO_Left_Tab>", lambda _e: self.cycle_tab(-1))
        r.bind("<Control-Alt-Right>", lambda _e: self.cycle_tab(1) or "break")
        r.bind("<Control-Alt-Left>", lambda _e: self.cycle_tab(-1) or "break")
        r.bind("<Control-Alt-Next>", lambda _e: self.open_adjacent_pdf(1))
        r.bind("<Control-Alt-Prior>", lambda _e: self.open_adjacent_pdf(-1))
        r.bind("<Control-Right>", lambda _e: self._key_page(1))
        r.bind("<Control-Left>", lambda _e: self._key_page(-1))
        r.bind("<Control-f>", lambda _e: self.focus_search())
        r.bind("<F3>", lambda _e: self.find_next(1))
        r.bind("<Shift-F3>", lambda _e: self.find_next(-1))
        r.bind("<Control-g>", lambda _e: self.focus_page_entry())
        r.bind("<Alt-Left>", lambda _e: self.go_back())
        r.bind("<F11>", lambda _e: self.toggle_fullscreen())
        r.bind("<Escape>", self._on_escape)
        for seq in ("<Control-plus>", "<Control-equal>", "<Control-KP_Add>"):
            r.bind(seq, lambda _e: self.zoom_step(1.2))
        for seq in ("<Control-minus>", "<Control-KP_Subtract>"):
            r.bind(seq, lambda _e: self.zoom_step(1 / 1.2))
        r.bind("<Control-0>", lambda _e: self.fit_width())
        r.bind("<Control-1>", lambda _e: self.zoom_to(1.0))

        r.bind("<Up>", lambda e: self._key_scroll(0, -60))
        r.bind("<Down>", lambda e: self._key_scroll(0, 60))
        r.bind("<Left>", lambda e: self._key_scroll(-60, 0))
        r.bind("<Right>", lambda e: self._key_scroll(60, 0))
        r.bind("<space>", lambda e: self._key_scroll(0, int(self.canvas.winfo_height() * 0.85)))
        r.bind("<Prior>", lambda e: None if self._typing() else self.prev_page())
        r.bind("<Next>", lambda e: None if self._typing() else self.next_page())
        r.bind("<Home>", lambda e: None if self._typing() else self.scroll_to_page(0))
        r.bind("<End>", lambda e: None if self._typing() else self._scroll_to_end())
        for ch in ("d", "D", "i", "I"):
            r.bind(f"<KeyPress-{ch}>", self._key_dark)

        r.bind_all("<MouseWheel>", self._on_mousewheel)
        r.bind_all("<Shift-MouseWheel>", self._on_shift_mousewheel)
        try:
            r.bind_all("<TouchpadScroll>", self._on_touchpad_scroll)
        except tk.TclError:
            pass
        r.bind_all("<Button-4>", lambda e: self._handle_scroll(0, 120, bool(e.state & 0x4)))
        r.bind_all("<Button-5>", lambda e: self._handle_scroll(0, -120, bool(e.state & 0x4)))

        c = self.canvas
        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Motion>", self._on_motion)
        c.bind("<ButtonPress-3>", self._on_right_click)
        c.bind("<Configure>", self._on_canvas_resize)

    def _typing(self) -> bool:
        try:
            return isinstance(self.root.focus_get(), (tk.Entry, ttk.Entry))
        except Exception:
            return False

    def _key_scroll(self, dx: int, dy: int):
        if not self._typing():
            self._scroll_pixels(dx, dy)

    def _key_page(self, step: int):
        if self._typing():
            return None
        if step > 0:
            self.next_page()
        else:
            self.prev_page()
        return "break"

    def _key_dark(self, _event):
        if not self._typing():
            self.toggle_dark()
            return "break"
        return None

    def _leave_entry(self):
        self.canvas.focus_set()
        return "break"

    def _on_escape(self, _event=None):
        if self._typing():
            self.canvas.focus_set()
            return
        if self.fullscreen:
            self.toggle_fullscreen()
            return
        st = self._get_tab()
        if st and (st.hits or st.search_term):
            self._clear_search(st)
    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        self.root.attributes("-fullscreen", self.fullscreen)


    def _get_tab(self):
        return self.tabs.get(self.active_tab_id)

    # --------------------------------------------------------------- tabs

    def open_files(self):
        initial = self.last_dir if os.path.isdir(self.last_dir) else os.path.expanduser("~")
        paths = filedialog.askopenfilenames(
            title="PDF-Dateien auswählen", initialdir=initial,
            filetypes=[("PDF-Dateien", "*.pdf"), ("Alle Dateien", "*.*")],
        )
        if paths:
            self.last_dir = os.path.dirname(paths[0])
            self.config["last_dir"] = self.last_dir
            save_config(self.config)
            for path in paths:
                self.add_pdf_tab(path)
        self.root.focus_force()
        self.canvas.focus_set()

    def add_pdf_tab(self, filepath: str, goto=None):
        """goto = (seite, y_pt) öffnet das PDF direkt an dieser Stelle."""
        state = None
        try:
            state = PdfTabState(filepath)
            if state.doc.needs_pass:
                ok = False
                for _ in range(3):
                    pw = simpledialog.askstring("Passwort", f"{state.title} ist geschützt.\nPasswort:",
                                                show="*", parent=self.root)
                    if pw is None:
                        break
                    if state.doc.authenticate(pw):
                        ok = True
                        break
                if not ok:
                    state.close()
                    return
            state.load_sizes()
        except Exception as exc:
            cleanup_error = ""
            if state is not None:
                try:
                    state.close()
                except Exception as close_exc:
                    cleanup_error = f"\n\nZusätzlicher Fehler beim Schließen: {close_exc}"
            messagebox.showerror(
                "Fehler beim Öffnen",
                f"Konnte Datei nicht öffnen:\n{exc}{cleanup_error}",
                parent=self.root,
            )
            return

        state.zoom_max = self._zoom_max_for(state)
        if goto:
            pno = max(0, min(state.total_pages - 1, int(goto[0])))
            state.current_page = pno
            state.anchor = (pno, max(0.0, float(goto[1]) - 20.0), 0.5)

        if not self.tabs:
            self.notebook.pack(side=tk.TOP, fill=tk.X, before=self.viewer_frame)

        frame = tk.Frame(self.notebook)
        title = state.title if len(state.title) <= 26 else state.title[:24] + "…"
        self.notebook.add(frame, text=f" {title}   ✕ ")
        tab_id = str(frame)
        self.tabs[tab_id] = state
        self.notebook.select(frame)
        self._activate(tab_id)
        self.canvas.focus_set()

    def on_tab_changed(self, _event=None):
        sel = self.notebook.select()
        if sel:
            self._activate(sel)

    def _activate(self, tab_id: str):
        if tab_id == self.active_tab_id or tab_id not in self.tabs:
            return
        prev = self._get_tab()
        if prev:
            prev.anchor = self._view_anchor()
            prev.clear_cache()
        self.active_tab_id = tab_id
        st = self.tabs[tab_id]

        self.canvas.delete("all")
        self._hint_id = None
        self.shown.clear()
        self.root.update_idletasks()

        anchor = st.anchor or (st.current_page, 0.0, 0.5)
        if st.fit_width:
            st.zoom = self._fit_zoom(st)
        self._compute_layout(st)
        self._scroll_to_anchor(anchor)

        self.total_lbl.config(text=f"/ {st.total_pages}")
        self.page_var.set(str(st.current_page + 1))
        self._update_zoom_label(st)
        self.search_var.set(st.search_term)
        self._update_count_label(st)
        self._schedule_render()

    def close_current_tab(self):
        if self.active_tab_id:
            self.close_tab(self.active_tab_id)

    def close_tab(self, tab_id: str):
        st = self.tabs.pop(tab_id, None)
        if not st:
            return
        if tab_id == self.active_tab_id:
            self.active_tab_id = None
        try:
            st.close()
        except Exception as exc:
            messagebox.showwarning(
                "Fehler beim Schließen",
                f"Das PDF konnte nicht ordnungsgemäß geschlossen werden:\n{exc}",
                parent=self.root,
            )
        self.notebook.forget(tab_id)
        if not self.tabs:
            self.notebook.pack_forget()
            self.canvas.delete("all")
            self.shown.clear()
            self.tops = []
            self.page_var.set("0")
            self.total_lbl.config(text="/ 0")
            self.count_lbl.config(text="")
            self.canvas.config(scrollregion=(0, 0, 1, 1))
            self._draw_hint()

    def cycle_tab(self, step: int):
        ids = self.notebook.tabs()
        if len(ids) > 1 and self.notebook.select() in ids:
            self.notebook.select(ids[(ids.index(self.notebook.select()) + step) % len(ids)])

    def open_adjacent_pdf(self, step: int):
        st = self._get_tab()
        if not st:
            return "break"

        directory = os.path.dirname(os.path.abspath(st.filepath))
        try:
            with os.scandir(directory) as entries:
                pdf_paths = sorted(
                    (
                        entry.path
                        for entry in entries
                        if entry.is_file() and entry.name.casefold().endswith(".pdf")
                    ),
                    key=lambda path: os.path.basename(path).casefold(),
                )
        except OSError as exc:
            messagebox.showerror(
                "PDF-Navigation",
                f"PDF-Dateien im Ordner konnten nicht gelesen werden:\n{exc}",
                parent=self.root,
            )
            return "break"

        current_path = os.path.normcase(os.path.abspath(st.filepath))
        normalized_paths = [os.path.normcase(os.path.abspath(path)) for path in pdf_paths]
        if current_path not in normalized_paths or len(pdf_paths) < 2:
            return "break"

        current_index = normalized_paths.index(current_path)
        target_path = pdf_paths[(current_index + step) % len(pdf_paths)]
        target_normalized = normalized_paths[(current_index + step) % len(pdf_paths)]

        for tab_id, open_state in self.tabs.items():
            open_path = os.path.normcase(os.path.abspath(open_state.filepath))
            if open_path == target_normalized:
                self.notebook.select(tab_id)
                return "break"

        self.add_pdf_tab(target_path)
        return "break"

    def _tab_index_at(self, x, y):
        try:
            return self.notebook.index(f"@{x},{y}")
        except tk.TclError:
            return None

    def _on_tab_click(self, event):
        idx = self._tab_index_at(event.x, event.y)
        if idx is None:
            return None
        # ttk.Notebook hat keine bbox-Funktion: rechten Tab-Rand durch Abtasten finden
        edge = event.x
        limit = event.x + 40
        while edge < limit and self._tab_index_at(edge + 1, event.y) == idx:
            edge += 1
        if edge < limit and edge - event.x <= 22:
            self.close_tab(self.notebook.tabs()[idx])
            return "break"
        return None

    def _on_tab_middle_click(self, event):
        idx = self._tab_index_at(event.x, event.y)
        if idx is not None:
            self.close_tab(self.notebook.tabs()[idx])

    # ------------------------------------------------------------- layout

    def _zoom_max_for(self, st: PdfTabState) -> float:
        mw = max(w for w, _ in st.page_sizes)
        mh = max(h for _, h in st.page_sizes)
        px_at_100 = mw * mh * self.px_per_pt ** 2
        zmax = ZOOM_MAX
        if px_at_100 * zmax * zmax > MAX_PAGE_PIXELS:
            zmax = math.sqrt(MAX_PAGE_PIXELS / px_at_100)
        return max(ZOOM_MIN * 1.5, zmax)

    def _fit_zoom(self, st: PdfTabState) -> float:
        cw = max(100, self.canvas.winfo_width())
        w_pt = st.page_sizes[min(st.current_page, st.total_pages - 1)][0]
        z = (cw - 2 * MARGIN) / (w_pt * self.px_per_pt)
        return max(ZOOM_MIN, min(st.zoom_max, z))

    def _compute_layout(self, st: PdfTabState):
        self.scale = st.zoom * self.px_per_pt
        s = self.scale
        self.widths = [max(1, int(round(w * s))) for w, _ in st.page_sizes]
        self.heights = [max(1, int(round(h * s))) for _, h in st.page_sizes]
        tops = []
        y = MARGIN
        for h in self.heights:
            tops.append(y)
            y += h + GAP
        self.tops = tops
        self.total_h = max(y - GAP + MARGIN, self.canvas.winfo_height())
        self.total_w = max(max(self.widths) + 2 * MARGIN, self.canvas.winfo_width())
        self.canvas.config(scrollregion=(0, 0, self.total_w, self.total_h))

    def _x0(self, pno: int) -> int:
        return (self.total_w - self.widths[pno]) // 2

    def _page_at_y(self, y: float) -> int:
        return max(0, min(len(self.tops) - 1, bisect_right(self.tops, y) - 1))

    def _view_anchor(self):
        if not self.tops:
            return (0, 0.0, 0.5)
        ay = self.canvas.canvasy(0)
        pno = self._page_at_y(ay)
        ypt = max(0.0, (ay - self.tops[pno]) / self.scale)
        xl, xr = self.canvas.xview()
        return (pno, ypt, (xl + xr) / 2.0)

    def _scroll_to_anchor(self, anchor):
        if not self.tops:
            return
        pno, ypt, xc = anchor
        pno = max(0, min(len(self.tops) - 1, pno))
        y = self.tops[pno] + ypt * self.scale
        self.canvas.yview_moveto(max(0.0, y / self.total_h))
        xl, xr = self.canvas.xview()
        self.canvas.xview_moveto(max(0.0, xc - (xr - xl) / 2.0))

    def _on_canvas_resize(self, _event):
        if not self.tabs:
            self._draw_hint()
            return
        if self._resize_job:
            self.root.after_cancel(self._resize_job)
        self._resize_job = self.root.after(40, self._do_resize)

    def _do_resize(self):
        self._resize_job = None
        st = self._get_tab()
        if not st:
            return
        anchor = self._view_anchor()
        if st.fit_width:
            st.zoom = self._fit_zoom(st)
            self._update_zoom_label(st)
        self._compute_layout(st)
        self._scroll_to_anchor(anchor)
        self._schedule_render()

    def _update_zoom_label(self, st: PdfTabState):
        self.zoom_lbl.config(text=f"{int(round(st.zoom * 100))}%")

    # ------------------------------------------------------------ zooming

    def _canvas_center(self):
        return self.canvas.winfo_width() / 2.0, self.canvas.winfo_height() / 2.0

    def zoom_step(self, factor: float):
        st = self._get_tab()
        if st:
            cx, cy = self._canvas_center()
            self._apply_zoom(st.zoom * factor, cx, cy, preview=False)

    def zoom_to(self, zoom: float):
        st = self._get_tab()
        if st:
            cx, cy = self._canvas_center()
            self._apply_zoom(zoom, cx, cy, preview=False)

    def fit_width(self):
        st = self._get_tab()
        if not st:
            return
        anchor = self._view_anchor()
        st.fit_width = True
        st.zoom = self._fit_zoom(st)
        self._finish_zoom_change(st, anchor_override=anchor, preview=False)

    def _apply_zoom(self, new_zoom: float, cx: float, cy: float, preview: bool):
        st = self._get_tab()
        if not st or not self.tops:
            return
        new_zoom = max(ZOOM_MIN, min(st.zoom_max, new_zoom))
        if abs(new_zoom - st.zoom) < 1e-6:
            return

        # Punkt unter dem Cursor merken (Seite + Offset in PDF-Punkten)
        ax = self.canvas.canvasx(cx)
        ay = self.canvas.canvasy(cy)
        pno = self._page_at_y(ay)
        s_old = self.scale
        ypt = (ay - self.tops[pno]) / s_old
        xpt = (ax - self._x0(pno)) / s_old

        st.zoom = new_zoom
        st.fit_width = False
        self._compute_layout(st)

        s = self.scale
        new_ax = self._x0(pno) + xpt * s
        new_ay = self.tops[pno] + ypt * s
        self.canvas.xview_moveto(max(0.0, (new_ax - cx) / self.total_w))
        self.canvas.yview_moveto(max(0.0, (new_ay - cy) / self.total_h))
        self._finish_zoom_change(st, preview=preview)

    def _finish_zoom_change(self, st, anchor_override=None, preview=False):
        if anchor_override is not None:
            self._compute_layout(st)
            self._scroll_to_anchor(anchor_override)
        self._update_zoom_label(st)
        if self._settle_job:
            self.root.after_cancel(self._settle_job)
            self._settle_job = None
        if preview:
            self._zooming = True
            self._settle_job = self.root.after(SETTLE_MS, self._settle_zoom)
        else:
            self._zooming = False
        self._schedule_render()

    def _settle_zoom(self):
        self._settle_job = None
        self._zooming = False
        self._schedule_render()

    # ------------------------------------------------------------ scrolling

    def _pointer_in_viewer(self):
        """Mauszeiger relativ zur Canvas, oder None wenn außerhalb des Viewers."""
        px, py = self.root.winfo_pointerx(), self.root.winfo_pointery()
        vx, vy = px - self.viewer_frame.winfo_rootx(), py - self.viewer_frame.winfo_rooty()
        if not (0 <= vx <= self.viewer_frame.winfo_width() and 0 <= vy <= self.viewer_frame.winfo_height()):
            return None
        return px - self.canvas.winfo_rootx(), py - self.canvas.winfo_rooty()

    def _on_mousewheel(self, event):
        self._handle_scroll(0, event.delta, bool(event.state & 0x0004))

    def _on_shift_mousewheel(self, event):
        self._handle_scroll(event.delta, 0, False)

    def _on_touchpad_scroll(self, event):
        raw = int(getattr(event, "delta", 0))
        dy = ctypes.c_short(raw & 0xFFFF).value
        dx = ctypes.c_short((raw >> 16) & 0xFFFF).value
        self._handle_scroll(-dx, dy, bool(event.state & 0x0004))

    def _handle_scroll(self, dx: int, dy: int, ctrl: bool):
        st = self._get_tab()
        if not st:
            return
        pos = self._pointer_in_viewer()
        if pos is None:
            return
        if ctrl:
            delta = dy if dy != 0 else dx
            if delta:
                delta = max(-240, min(240, delta))
                self._apply_zoom(st.zoom * (1.0012 ** delta), pos[0], pos[1], preview=True)
            return

        # Sub-Pixel sammeln, damit langsame Zwei-Finger-Gesten nichts verlieren
        self._scroll_acc_x += -dx * 0.9
        self._scroll_acc_y += -dy * 0.9
        step_x, step_y = int(self._scroll_acc_x), int(self._scroll_acc_y)
        if step_x or step_y:
            self._scroll_acc_x -= step_x
            self._scroll_acc_y -= step_y
            self._scroll_pixels(step_x, step_y)

    def _scroll_pixels(self, dx: int, dy: int):
        if not self._get_tab():
            return
        if dy:
            self.canvas.yview_scroll(dy, "units")
        if dx:
            self.canvas.xview_scroll(dx, "units")

    def _on_yscroll(self, first, last):
        self.v_scroll.set(first, last)
        self._schedule_render()

    def _on_press(self, event):
        self.canvas.focus_set()
        self._press = (event.x, event.y, bool(event.state & 0x0004))
        self._dragged = False
        self.canvas.scan_mark(event.x, event.y)

    def _on_drag(self, event):
        if not self._press:
            return
        if not self._dragged:
            if abs(event.x - self._press[0]) < 4 and abs(event.y - self._press[1]) < 4:
                return
            self._dragged = True
            self.canvas.config(cursor="fleur")
        self.canvas.scan_dragto(event.x, event.y, gain=1)

    def _on_release(self, event):
        press, dragged = self._press, self._dragged
        self._press = None
        self._dragged = False
        self._cursor = ""
        self.canvas.config(cursor="")
        if press and not dragged:
            st = self._get_tab()
            lk = self._link_at(event.x, event.y) if st else None
            if lk:
                self._activate_link(st, lk, new_tab=press[2])

    def _on_motion(self, event):
        if self._press:
            return
        cur = "hand2" if (self._get_tab() and self._link_at(event.x, event.y)) else ""
        if cur != self._cursor:
            self._cursor = cur
            self.canvas.config(cursor=cur)

    # ---------------------------------------------------------- navigation

    def prev_page(self):
        st = self._get_tab()
        if st:
            self.scroll_to_page(st.current_page - 1)

    def next_page(self):
        st = self._get_tab()
        if st:
            self.scroll_to_page(st.current_page + 1)

    def scroll_to_page(self, pno: int):
        st = self._get_tab()
        if not st or not self.tops:
            return
        pno = max(0, min(st.total_pages - 1, pno))
        self.canvas.yview_moveto(max(0.0, (self.tops[pno] - GAP // 2) / self.total_h))
        st.current_page = pno
        self.page_var.set(str(pno + 1))

    def _scroll_to_end(self):
        if self._get_tab():
            self.canvas.yview_moveto(1.0)

    def jump_to_entered_page(self, _event=None):
        st = self._get_tab()
        if st:
            try:
                target = int(self.page_var.get()) - 1
                if 0 <= target < st.total_pages:
                    self.scroll_to_page(target)
            except ValueError:
                pass
        self.canvas.focus_set()
        return "break"

    def focus_page_entry(self):
        self.page_entry.focus_set()
        self.page_entry.select_range(0, tk.END)

    # --------------------------------------------------------------- links

    def _links_for(self, st: PdfTabState, pno: int):
        lk = st.links.get(pno)
        if lk is None:
            try:
                lk = st.doc[pno].get_links()
            except Exception:
                lk = []
            st.links[pno] = lk
        return lk

    def _link_at(self, cx, cy):
        if not self.tops:
            return None
        st = self._get_tab()
        ax, ay = self.canvas.canvasx(cx), self.canvas.canvasy(cy)
        pno = self._page_at_y(ay)
        top, h, w, x0 = self.tops[pno], self.heights[pno], self.widths[pno], self._x0(pno)
        if not (top <= ay <= top + h and x0 <= ax <= x0 + w):
            return None
        px, py = (ax - x0) / self.scale, (ay - top) / self.scale
        for lk in self._links_for(st, pno):
            r = lk.get("from")
            if r is not None and r.x0 <= px <= r.x1 and r.y0 <= py <= r.y1:
                return lk
        return None

    def _push_back(self):
        st = self._get_tab()
        if st:
            st.back_stack.append(self._view_anchor())
            del st.back_stack[:-50]

    def go_back(self):
        st = self._get_tab()
        if st and st.back_stack:
            self._scroll_to_anchor(st.back_stack.pop())

    def _jump_to_position(self, pno: int, ypt: float):
        st = self._get_tab()
        if not st or not self.tops:
            return
        pno = max(0, min(st.total_pages - 1, pno))
        y = self.tops[pno] + max(0.0, ypt - 20.0) * self.scale
        self.canvas.yview_moveto(max(0.0, y / self.total_h))
        st.current_page = pno

    def _activate_link(self, st: PdfTabState, lk: dict, new_tab: bool = False):
        kind = lk.get("kind")
        if kind == pymupdf.LINK_GOTO:
            pno = lk.get("page", -1)
            if pno is None or pno < 0:
                return
            to = lk.get("to")
            ypt = float(getattr(to, "y", 0.0) or 0.0)
            if new_tab:
                self.add_pdf_tab(st.filepath, goto=(pno, ypt))
            else:
                self._push_back()
                self._jump_to_position(pno, ypt)
        elif kind == pymupdf.LINK_URI:
            self._open_uri(lk.get("uri", ""))
        elif kind == pymupdf.LINK_GOTOR:
            fname = lk.get("file") or ""
            target = fname if os.path.isabs(fname) else os.path.join(os.path.dirname(st.filepath), fname)
            if os.path.isfile(target) and target.lower().endswith(".pdf"):
                self.add_pdf_tab(target, goto=(max(0, lk.get("page", 0) or 0), 0.0))
            else:
                messagebox.showinfo("Link", f"Verknüpfte Datei nicht gefunden:\n{fname}", parent=self.root)
        elif kind == pymupdf.LINK_NAMED:
            name = (lk.get("name") or "").lower()
            self._push_back()
            if name == "nextpage":
                self.next_page()
            elif name == "prevpage":
                self.prev_page()
            elif name == "firstpage":
                self.scroll_to_page(0)
            elif name == "lastpage":
                self.scroll_to_page(st.total_pages - 1)
        else:
            messagebox.showinfo("Link", "Dieser Link-Typ wird nicht unterstützt.", parent=self.root)

    def _open_uri(self, uri: str):
        scheme = uri.split(":", 1)[0].lower() if ":" in uri else ""
        if scheme not in ("http", "https", "mailto", "ftp"):
            messagebox.showinfo("Link", f"Aus Sicherheitsgründen nicht geöffnet:\n{uri}", parent=self.root)
            return
        if self.ext_links_var.get() == "ask":
            if not messagebox.askyesno("Externen Link öffnen?", uri, parent=self.root):
                return
        webbrowser.open(uri)

    def _copy_link(self, lk: dict):
        kind = lk.get("kind")
        if kind == pymupdf.LINK_URI:
            text = lk.get("uri", "")
        elif kind == pymupdf.LINK_GOTO:
            text = f"Seite {lk.get('page', 0) + 1}"
        else:
            text = lk.get("file") or lk.get("name") or ""
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def _on_right_click(self, event):
        self.canvas.focus_set()
        st = self._get_tab()
        m = self.ctx
        m.delete(0, "end")
        lk = self._link_at(event.x, event.y) if st else None
        if lk:
            m.add_command(label="Link öffnen", command=lambda: self._activate_link(st, lk))
            if lk.get("kind") in (pymupdf.LINK_GOTO, pymupdf.LINK_GOTOR):
                m.add_command(label="In neuem Tab öffnen   (Strg+Klick)",
                              command=lambda: self._activate_link(st, lk, new_tab=True))
            m.add_command(label="Link-Adresse kopieren", command=lambda: self._copy_link(lk))
            m.add_separator()
        m.add_command(label="PDF öffnen…", command=self.open_files)
        m.add_command(label="Zurück (Alt+←)", command=self.go_back,
                      state=tk.NORMAL if (st and st.back_stack) else tk.DISABLED)
        m.add_command(label="Dark Mode ein/aus", command=self.toggle_dark)
        m.add_command(label="Seitenbreite anpassen", command=self.fit_width)
        m.tk_popup(event.x_root, event.y_root)

    # --------------------------------------------------------------- search

    def focus_search(self):
        self.search_entry.focus_set()
        self.search_entry.select_range(0, tk.END)

    def _on_search_enter(self, _event, step: int):
        self._search_submit(step)
        return "break"

    def find_next(self, step: int):
        if not self.search_var.get().strip() and not (self._get_tab() and self._get_tab().search_term):
            self.focus_search()
            return
        self._search_submit(step)

    def _search_submit(self, step: int):
        st = self._get_tab()
        if not st:
            return
        term = self.search_var.get().strip()
        if not term:
            self._clear_search(st)
            return
        if term == st.search_term:
            if st.search_done and st.hits:
                self._goto_hit((st.search_idx + step) % len(st.hits))
            return          # läuft noch bzw. keine Treffer: nichts neu starten
        self._start_search(st, term)

    def _clear_search(self, st: PdfTabState):
        st.search_token += 1
        st.search_term = ""
        st.search_done = False
        st.hits = []
        st.hits_by_page = {}
        st.search_idx = -1
        self.search_var.set("")
        self._update_count_label(st)
        self._redraw_hits()

    def _start_search(self, st: PdfTabState, term: str):
        st.search_token += 1
        token = st.search_token
        st.search_term = term
        st.search_done = False
        st.hits = []
        st.hits_by_page = {}
        st.search_idx = -1
        self._redraw_hits()
        self._update_count_label(st, progress=0)
        self._search_step(st, token, 0)

    def _search_step(self, st: PdfTabState, token: int, pno: int):
        """Durchsucht in Zeitscheiben, damit die Oberfläche flüssig bleibt."""
        if st.closed or token != st.search_token:
            return
        n = st.total_pages
        t0 = time.perf_counter()
        while pno < n and time.perf_counter() - t0 < 0.03:
            try:
                for r in st.doc[pno].search_for(st.search_term):
                    st.hits.append((pno, r))
            except Exception:
                pass
            pno += 1
        if pno < n:
            if st is self._get_tab():
                self._update_count_label(st, progress=pno * 100 // n)
            self.root.after(1, lambda: self._search_step(st, token, pno))
            return

        st.search_done = True
        for i, (p, r) in enumerate(st.hits):
            st.hits_by_page.setdefault(p, []).append((i, r))
        if st.hits:
            st.search_idx = next((i for i, (p, _r) in enumerate(st.hits) if p >= st.current_page), 0)
            if st is self._get_tab():
                self._goto_hit(st.search_idx)
        elif st is self._get_tab():
            self._update_count_label(st)

    def _goto_hit(self, idx: int):
        st = self._get_tab()
        if not st or not st.hits or not self.tops:
            return
        st.search_idx = idx
        pno, r = st.hits[idx]
        s = self.scale
        ty = self.tops[pno] + r.y0 * s
        th = (r.y1 - r.y0) * s
        tx = self._x0(pno) + r.x0 * s
        tw = (r.x1 - r.x0) * s
        ch, cw = self.canvas.winfo_height(), self.canvas.winfo_width()
        view_y, view_x = self.canvas.canvasy(0), self.canvas.canvasx(0)

        if not (view_y + 40 <= ty and ty + th <= view_y + ch - 40):
            self.canvas.yview_moveto(max(0.0, (ty - ch * 0.33) / self.total_h))
        if tx < view_x + 20 or tx + tw > view_x + cw - 20:
            self.canvas.xview_moveto(max(0.0, (tx - cw * 0.25) / self.total_w))

        self._update_count_label(st)
        self._redraw_hits()
        self._schedule_render()

    def _update_count_label(self, st: PdfTabState, progress=None):
        if not st or not st.search_term:
            self.count_lbl.config(text="", fg=self.pal["fg"])
        elif not st.search_done:
            self.count_lbl.config(text=f"Suche … {progress or 0}%", fg=self.pal["muted"])
        elif not st.hits:
            self.count_lbl.config(text="Keine Treffer", fg=self.pal["bad"])
        else:
            pno = st.hits[st.search_idx][0]
            self.count_lbl.config(text=f"{st.search_idx + 1} / {len(st.hits)}  ·  S. {pno + 1}",
                                  fg=self.pal["fg"])

    def _redraw_hits(self):
        st = self._get_tab()
        for pno in list(self.shown):
            self._draw_hits(st, pno)

    def _draw_hits(self, st, pno: int):
        self.canvas.delete(f"hit{pno}")
        if not st:
            return
        hits = st.hits_by_page.get(pno)
        if not hits:
            return
        s, x0, y0 = self.scale, self._x0(pno), self.tops[pno]
        for idx, r in hits:
            cur = idx == st.search_idx
            self.canvas.create_rectangle(
                x0 + r.x0 * s - 1, y0 + r.y0 * s - 1, x0 + r.x1 * s + 1, y0 + r.y1 * s + 1,
                fill=HIT_CURRENT if cur else HIT_COLOR, stipple="gray50",
                outline=HIT_CURRENT if cur else "", width=2 if cur else 1, tags=(f"hit{pno}",),
            )

    # ----------------------------------------------------------- dark mode

    def toggle_dark(self):
        self.set_dark(not self.dark)

    def set_dark(self, value: bool):
        self.dark = bool(value)
        self.dark_var.set(self.dark)
        self._save_prefs()
        self._apply_theme()
        for st in self.tabs.values():
            st.clear_cache()
        self.canvas.delete("all")
        self.shown.clear()
        if self.tabs:
            self._update_count_label(self._get_tab())
            self._schedule_render()
        else:
            self._hint_id = None
            self._draw_hint()

    def _save_prefs(self):
        self.config["dark"] = self.dark
        self.config["external_links"] = self.ext_links_var.get()
        save_config(self.config)

    # ----------------------------------------------------------- rendering

    def _schedule_render(self):
        if self._render_job is None:
            self._render_job = self.root.after_idle(self._render_visible)

    def _render(self, st: PdfTabState, pno: int) -> Image.Image:
        try:
            return st.renderer.render(
                pno,
                RenderOptions(scale=self.scale, dark=self.dark),
            )
        except (OSError, RuntimeError, pymupdf.FileDataError) as exc:
            messagebox.showerror(
                "Fehler beim Rendern",
                f"Die Seite {pno + 1} konnte nicht dargestellt werden:\n{exc}",
                parent=self.root,
            )
            return Image.new(
                "RGB",
                (self.widths[pno], self.heights[pno]),
                self.pal["page_bg"],
            )

    def _render_visible(self):
        self._render_job = None
        st = self._get_tab()
        if not st or not self.tops:
            return

        ch = self.canvas.winfo_height()
        y_top = self.canvas.canvasy(0)
        y_bot = y_top + ch
        first = self._page_at_y(y_top - PREFETCH_PX)
        last = self._page_at_y(y_bot + PREFETCH_PX)

        active = self._page_at_y((y_top + y_bot) / 2.0)
        st.current_page = active
        if self.root.focus_get() is not self.page_entry:
            self.page_var.set(str(active + 1))

        for pno in list(self.shown):
            if pno < first or pno > last:
                rec = self.shown.pop(pno)
                self.canvas.delete(rec["rect"])
                if rec["img"] is not None:
                    self.canvas.delete(rec["img"])
                self.canvas.delete(f"hit{pno}")

        for pno in range(first, last + 1):
            self._ensure_page(st, pno)

        if not self._zooming:
            self._start_prefetch(active)

    def _ensure_page(self, st: PdfTabState, pno: int):
        w, h = self.widths[pno], self.heights[pno]
        x0, y0 = self._x0(pno), self.tops[pno]
        pos = (x0, y0, w, h)
        key = (round(self.scale, 4), self.dark)

        rec = self.shown.get(pno)
        if rec is None:
            rect = self.canvas.create_rectangle(x0, y0, x0 + w, y0 + h, fill=self.pal["page_bg"], outline="")
            rec = {"rect": rect, "img": None, "photo": None, "src": None,
                   "key": None, "sharp": False, "pos": None}
            self.shown[pno] = rec

        if rec["key"] == key and rec["sharp"]:
            if rec["pos"] != pos:
                self.canvas.coords(rec["rect"], x0, y0, x0 + w, y0 + h)
                self.canvas.coords(rec["img"], x0, y0)
                rec["pos"] = pos
                self._draw_hits(st, pno)
            return

        if self._zooming:
            # Schnelle Vorschau: das letzte scharfe Bild einfach skalieren
            self.canvas.coords(rec["rect"], x0, y0, x0 + w, y0 + h)
            rec["pos"] = pos
            if rec["src"] is None:
                return
            img = rec["src"].resize((w, h), Image.Resampling.BILINEAR)
            sharp = False
        else:
            img = self._render(st, pno)
            sharp = True

        photo = ImageTk.PhotoImage(img)
        if rec["img"] is None:
            rec["img"] = self.canvas.create_image(x0, y0, anchor=tk.NW, image=photo)
        else:
            self.canvas.itemconfig(rec["img"], image=photo)
            self.canvas.coords(rec["img"], x0, y0)
        self.canvas.coords(rec["rect"], x0, y0, x0 + w, y0 + h)
        rec["photo"] = photo
        rec["pos"] = pos
        rec["sharp"] = sharp
        if sharp:
            rec["src"] = img
            rec["key"] = key
        self._draw_hits(st, pno)

    def _start_prefetch(self, center: int):
        if self._prefetch_job:
            self.root.after_cancel(self._prefetch_job)
        self._prefetch_queue = [center + 1, center - 1, center + 2, center - 2, center + 3]
        self._prefetch_job = self.root.after(60, self._prefetch_step)

    def _prefetch_step(self):
        self._prefetch_job = None
        st = self._get_tab()
        if not st or self._zooming or not self.tops:
            return
        while self._prefetch_queue:
            pno = self._prefetch_queue.pop(0)
            options = RenderOptions(scale=self.scale, dark=self.dark)
            if 0 <= pno < st.total_pages and not st.renderer.contains(pno, options):
                self._render(st, pno)
                break
        if self._prefetch_queue:
            self._prefetch_job = self.root.after(15, self._prefetch_step)
