import os
import sys
import tkinter as tk
from tkinter import messagebox

from config_utils import enable_windows_dpi_awareness


def start_app(root: tk.Tk):
    try:
        from reader_ui import PdfReader
    except ImportError as exc:
        # Codespaces installs these dependencies during container creation.
        messagebox.showerror("Fehlende Pakete", f"Bitte installieren: pip install pymupdf pillow\n\n{exc}")
        sys.exit(1)

    app = PdfReader(root)

    # PDFs, die per Kommandozeile / "Öffnen mit" übergeben wurden
    startup_files = [p for p in sys.argv[1:] if os.path.isfile(p)]
    if startup_files:
        root.after(50, lambda: [app.add_pdf_tab(p) for p in startup_files])


if __name__ == "__main__":
    enable_windows_dpi_awareness()
    root = tk.Tk()
    root.title("PDF Reader")
    root.geometry("1150x820")
    root.configure(bg="#17181a")
    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))

    # Window sofort anzeigen, bevor schwere Module geladen werden
    root.update()

    root.after(10, lambda: start_app(root))
    root.mainloop()