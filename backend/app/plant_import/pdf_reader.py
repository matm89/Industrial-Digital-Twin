"""Lectura de P&ID en PDF vectorial (exportado de AutoCAD, Plant 3D, SmartPlant, AVEVA…).

Se usa ``pypdfium2`` (PDFium, licencia Apache-2.0/BSD) para sacar el texto con sus coordenadas,
sin OCR ni red:

- Cada trozo de texto de la página (un rótulo, una línea de una tabla) se parte en palabras y se
  quedan las que tienen forma de tag (``is_tag``), con su confianza según la forma.
- **Burbujas ISA**: en un instrumento, las letras de función (``FT``) y el número de lazo
  (``101``) suelen ser dos textos, uno encima del otro dentro del círculo. Se unen en ``FT-101``
  si el número está justo debajo de las letras y centrado con ellas.
- Los textos del **cajetín** (número de plano, revisión, hoja…) bajan de confianza.

Si el PDF no tiene texto (escaneado, o con el texto convertido en líneas al exportar) se lanza
``NoTextError``: ese plano solo lo puede leer el lector con IA.

También renderiza páginas a PNG en escala de grises para el lector con IA (``render_tiles``).
"""

from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass
from typing import Any

from app.plant_import.sources import (
    Extracted,
    NoTextError,
    RawTag,
    is_tag,
    shape_confidence,
)
from app.tabular import TableFormatError

MAX_PAGES = 50
_LETTERS_RE = re.compile(r"[A-Z]{1,5}")
_NUMBER_RE = re.compile(r"[0-9]{1,6}[A-Z]?")
_WORD_RE = re.compile(r"[^\s,;:()\[\]{}<>']+")
_TITLE_WORDS = frozenset(
    "DRAWING DWG DOC DOCUMENT REV REVISION SHEET HOJA PLANO FECHA DATE SCALE ESCALA "
    "PROJECT PROYECTO DIBUJADO DRAWN CHECKED REVISADO APPROVED APROBADO".split()
)
BUBBLE_CONFIDENCE = 0.8


def _pdfium() -> Any:
    try:
        import pypdfium2  # type: ignore[import-untyped]
    except ImportError as exc:  # pragma: no cover - depende de la instalación
        raise TableFormatError(
            "Falta la librería para leer PDF: pip install pypdfium2 (incluida en el ejecutable)"
        ) from exc
    return pypdfium2


def pdf_available() -> bool:
    try:
        import pypdfium2  # noqa: F401
    except ImportError:  # pragma: no cover
        return False
    return True


@dataclass(frozen=True)
class TextBox:
    text: str
    left: float
    bottom: float
    right: float
    top: float

    @property
    def height(self) -> float:
        return max(self.top - self.bottom, 0.1)

    @property
    def cx(self) -> float:
        return (self.left + self.right) / 2

    @property
    def cy(self) -> float:
        return (self.bottom + self.top) / 2


def _open(name: str, data: bytes) -> Any:
    pdfium = _pdfium()
    try:
        return pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        raise TableFormatError(f"{name}: no se puede abrir el PDF ({exc})") from exc


def page_boxes(page: Any) -> list[TextBox]:
    """Trozos de texto de una página con su rectángulo (puntos PDF, origen abajo)."""
    textpage = page.get_textpage()
    try:
        boxes: list[TextBox] = []
        for i in range(textpage.count_rects()):
            left, bottom, right, top = textpage.get_rect(i)
            text = textpage.get_text_bounded(left, bottom, right, top).strip()
            if text:
                boxes.append(TextBox(text, left, bottom, right, top))
        return boxes
    finally:
        textpage.close()


def _bubbles(boxes: list[TextBox]) -> list[tuple[str, TextBox, TextBox]]:
    """Pares (tag, letras, número) de burbujas ISA: número justo debajo de las letras."""
    letters = [b for b in boxes if _LETTERS_RE.fullmatch(b.text)]
    numbers = [b for b in boxes if _NUMBER_RE.fullmatch(b.text)]
    used: set[int] = set()
    out: list[tuple[str, TextBox, TextBox]] = []
    for lb in letters:
        best: tuple[float, int] | None = None
        for k, nb in enumerate(numbers):
            if k in used:
                continue
            h = max(lb.height, nb.height)
            dy = lb.cy - nb.cy  # positivo: el número está debajo
            dx = abs(lb.cx - nb.cx)
            if 0.3 * h <= dy <= 2.2 * h and dx <= 1.2 * h + 0.25 * (lb.right - lb.left):
                score = dy + dx
                if best is None or score < best[0]:
                    best = (score, k)
        if best is not None:
            used.add(best[1])
            nb = numbers[best[1]]
            out.append((f"{lb.text}-{nb.text}", lb, nb))
    return out


def tags_on_page(boxes: list[TextBox], page_no: int) -> list[RawTag]:
    tags: list[RawTag] = []
    for box in boxes:
        words = _WORD_RE.findall(box.text)
        title = any(w.upper().rstrip(".") in _TITLE_WORDS for w in words)
        for word in words:
            word = word.strip(".-_")
            if not is_tag(word):
                continue
            conf = shape_confidence(word)
            hint = ""
            if title:
                conf, hint = round(conf * 0.5, 2), "texto del cajetín"
            tags.append(RawTag(word, page=page_no, confidence=conf, hint=hint))
    for tag, _, _ in _bubbles(boxes):
        if is_tag(tag):
            tags.append(
                RawTag(tag, page=page_no, confidence=BUBBLE_CONFIDENCE, hint="burbuja ISA unida")
            )
    return tags


def _merge(tags: list[RawTag]) -> list[RawTag]:
    """Un tag por texto (sin distinguir mayúsculas), con la mayor confianza y su primera página."""
    best: dict[str, RawTag] = {}
    order: list[str] = []
    for t in tags:
        key = t.tag.upper()
        if key not in best:
            best[key] = t
            order.append(key)
        elif t.confidence > best[key].confidence:
            best[key] = RawTag(t.tag, t.description, t.row, best[key].page, t.confidence, t.hint)
    return [best[k] for k in order]


def from_pdf(name: str, data: bytes, max_pages: int = MAX_PAGES) -> Extracted:
    doc = _open(name, data)
    try:
        n_pages = len(doc)
        warnings: list[str] = []
        if n_pages > max_pages:
            warnings.append(f"Solo se leen las primeras {max_pages} de {n_pages} páginas")
        all_tags: list[RawTag] = []
        n_texts = 0
        for i in range(min(n_pages, max_pages)):
            page = doc[i]
            try:
                boxes = page_boxes(page)
            finally:
                page.close()
            n_texts += len(boxes)
            all_tags.extend(tags_on_page(boxes, i + 1))
    finally:
        doc.close()
    if n_texts == 0:
        raise NoTextError(
            f"{name}: el PDF no tiene texto (está escaneado o el texto se exportó como líneas). "
            "Usa «Leer con IA» (si está activada) o exporta de nuevo el plano con texto"
        )
    tags = _merge(all_tags)
    pages = min(n_pages, max_pages)
    detail = f"texto vectorial del PDF ({pages} pág., {n_texts} textos)"
    return Extracted(tags, "text", detail, warnings)


# ======================================================================== render para la IA
def _png_gray(width: int, height: int, stride: int, buf: bytes) -> bytes:
    """PNG en escala de grises (8 bits) sin dependencias: filtro 0 por fila + zlib."""
    raw = bytearray()
    for y in range(height):
        raw.append(0)
        raw += buf[y * stride : y * stride + width]

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body))
            + kind
            + body
            + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )


@dataclass(frozen=True)
class Tile:
    page: int  # 1 = primera
    row: int
    col: int
    grid: int
    png: bytes
    # zona dentro de la página, en fracciones (origen arriba a la izquierda)
    x0: float = 0.0
    y0: float = 0.0
    fw: float = 1.0
    fh: float = 1.0

    @property
    def label(self) -> str:
        if self.grid == 1:
            return f"página {self.page}"
        return f"página {self.page}, zona {self.row + 1}-{self.col + 1} de {self.grid}x{self.grid}"


def _crop(buf: bytes, stride: int, x0: int, y0: int, w: int, h: int) -> bytes:
    out = bytearray()
    for y in range(y0, y0 + h):
        out += buf[y * stride + x0 : y * stride + x0 + w]
    return bytes(out)


def render_tiles(
    name: str,
    data: bytes,
    max_pages: int,
    grid: int,
    tile_px: int = 1568,
    first_page: int = 1,
) -> tuple[list[Tile], int]:
    """Páginas renderizadas y divididas en ``grid``×``grid`` zonas con un 8 % de solape.

    Cada zona mide como mucho ``tile_px`` de lado (lo que el modelo ve sin reducir), así un P&ID
    denso conserva legibles los textos pequeños. Devuelve las zonas y el nº total de páginas.
    """
    doc = _open(name, data)
    tiles: list[Tile] = []
    try:
        n_pages = len(doc)
        for i in range(first_page - 1, min(n_pages, first_page - 1 + max_pages)):
            page = doc[i]
            try:
                w_pt, h_pt = page.get_size()
                overlap = 0.08
                # la página entera mide grid zonas menos los solapes
                span = tile_px * (grid - overlap * (grid - 1))
                scale = span / max(w_pt, h_pt)
                bitmap = page.render(scale=scale, grayscale=True)
                try:
                    width, height = bitmap.width, bitmap.height
                    stride = bitmap.stride
                    buf = bytes(bitmap.buffer)
                finally:
                    bitmap.close()
            finally:
                page.close()
            tw = min(width, round(width / (grid - overlap * (grid - 1))))
            th = min(height, round(height / (grid - overlap * (grid - 1))))
            for r in range(grid):
                for c in range(grid):
                    x0 = 0 if grid == 1 else round(c * (width - tw) / (grid - 1))
                    y0 = 0 if grid == 1 else round(r * (height - th) / (grid - 1))
                    png = _png_gray(tw, th, tw, _crop(buf, stride, x0, y0, tw, th))
                    frac = (x0 / width, y0 / height, tw / width, th / height)
                    tiles.append(Tile(i + 1, r, c, grid, png, *frac))
    finally:
        doc.close()
    return tiles, n_pages


__all__ = ["TextBox", "Tile", "from_pdf", "page_boxes", "pdf_available", "render_tiles"]
