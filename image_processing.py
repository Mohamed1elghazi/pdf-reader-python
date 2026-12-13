import math
from collections import OrderedDict
from dataclasses import dataclass

import pymupdf
from PIL import Image

DEFAULT_CACHE_BUDGET = 256 * 1024 * 1024

# Dark Mode: Farben invertieren und auf einen weichen Dunkelbereich abbilden
# (statt reinem Schwarz/Weiß). Läuft als EINE Lookup-Tabelle -> sehr schnell.
_DARK_LOW = (18, 19, 21)       # entspricht der Seitenhintergrundfarbe #121315
_DARK_HIGH = (222, 224, 228)   # "Papier-Weiß" wird zu hellem Grau (Text)


def _build_dark_lut() -> list[int]:
    lut: list[int] = []
    for ch in range(3):
        lo, hi = _DARK_LOW[ch], _DARK_HIGH[ch]
        lut.extend(round(lo + (255 - v) * (hi - lo) / 255.0) for v in range(256))
    return lut


_DARK_LUT = _build_dark_lut()


@dataclass(frozen=True)
class RenderOptions:
    scale: float = 1.0
    dark: bool = False


def _validate_render_options(
    doc: pymupdf.Document,
    pno: int,
    options: RenderOptions,
) -> None:
    if not 0 <= pno < doc.page_count:
        raise IndexError(
            f"Page {pno + 1} does not exist; the document has {doc.page_count} pages."
        )
    if not math.isfinite(options.scale) or options.scale <= 0:
        raise ValueError("Scale must be a finite number greater than zero.")


def render_page(
    doc: pymupdf.Document,
    pno: int,
    scale: float = 1.0,
    dark: bool = False,
) -> Image.Image:
    """Render one page while preserving the original helper API."""
    options = RenderOptions(scale=scale, dark=dark)
    _validate_render_options(doc, pno, options)

    page = doc[pno]
    pix = page.get_pixmap(
        matrix=pymupdf.Matrix(options.scale, options.scale),
        colorspace=pymupdf.csRGB,
        alpha=False,
    )
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    if options.dark:
        img = img.point(_DARK_LUT)
    return img


class PageRenderer:
    """Render pages with a bounded LRU cache."""

    def __init__(
        self,
        doc: pymupdf.Document,
        cache_budget: int = DEFAULT_CACHE_BUDGET,
    ):
        if cache_budget < 1:
            raise ValueError("cache_budget must be greater than zero.")

        self.doc = doc
        self.cache_budget = cache_budget
        self._cache: OrderedDict[tuple[int, float, bool], Image.Image] = OrderedDict()
        self._cache_bytes = 0

    def render(self, pno: int, options: RenderOptions = RenderOptions()) -> Image.Image:
        _validate_render_options(self.doc, pno, options)
        key = (pno, round(options.scale, 4), options.dark)

        image = self._cache.get(key)
        if image is not None:
            self._cache.move_to_end(key)
            return image

        image = render_page(
            self.doc,
            pno,
            scale=options.scale,
            dark=options.dark,
        )
        self._cache[key] = image
        self._cache_bytes += image.width * image.height * 3

        while self._cache_bytes > self.cache_budget and len(self._cache) > 1:
            _, old_image = self._cache.popitem(last=False)
            self._cache_bytes -= old_image.width * old_image.height * 3

        return image

    def contains(self, pno: int, options: RenderOptions = RenderOptions()) -> bool:
        _validate_render_options(self.doc, pno, options)
        key = (pno, round(options.scale, 4), options.dark)
        return key in self._cache

    def clear(self) -> None:
        self._cache.clear()
        self._cache_bytes = 0
