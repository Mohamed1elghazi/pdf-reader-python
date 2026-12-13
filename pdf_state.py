import os

import pymupdf

from image_processing import PageRenderer

PageSize = tuple[float, float]
ViewAnchor = tuple[int, float, float]
SearchHit = tuple[int, pymupdf.Rect]
PageSearchHit = tuple[int, pymupdf.Rect]


class PdfTabState:
    """Alles, was zu genau einem geöffneten PDF (= ein Tab) gehört."""

    def __init__(self, filepath: str):
        self.filepath = filepath
        self.title = os.path.basename(filepath)
        self.doc: pymupdf.Document = pymupdf.open(filepath)
        self.total_pages: int = 0
        self.page_sizes: list[PageSize] = []
        self.closed: bool = False

        # Ansicht
        self.zoom: float = 1.0
        self.fit_width: bool = True
        self.current_page: int = 0
        self.anchor: ViewAnchor | None = None
        self.back_stack: list[ViewAnchor] = []
        self.zoom_max: float = 4.0

        # Links (pro Seite gecacht)
        self.links: dict[int, list[dict]] = {}

        # Suche
        self.search_term: str = ""
        self.search_token: int = 0
        self.search_done: bool = False
        self.hits: list[SearchHit] = []
        self.hits_by_page: dict[int, list[PageSearchHit]] = {}
        self.search_idx: int = -1

        self.renderer: PageRenderer = PageRenderer(self.doc)

    def load_sizes(self) -> None:
        """Erst nach erfolgreicher Authentifizierung aufrufen (bei Passwort-PDFs)."""
        if self.closed:
            raise RuntimeError("Cannot load page sizes after the PDF has been closed.")

        total_pages = len(self.doc)
        if total_pages == 0:
            raise ValueError("Das PDF enthält keine Seiten.")

        page_sizes: list[PageSize] = []
        for pno in range(total_pages):
            r = self.doc[pno].rect
            page_sizes.append((max(1.0, r.width), max(1.0, r.height)))

        self.total_pages = total_pages
        self.page_sizes = page_sizes

    def clear_cache(self) -> None:
        self.renderer.clear()

    def close(self) -> None:
        """Close the PDF and release cached images; safe to call more than once."""
        if self.closed:
            return

        self.closed = True
        self.clear_cache()
        self.doc.close()
