"""Fondo del sinóptico a partir del P&ID: PDF vectorial, PDF escaneado o imagen.

- **PDF vectorial** (exportado del CAD): se renderiza la página dos veces, con texto y **sin
  objetos de texto** (se quitan del PDF en memoria antes de renderizar, también dentro de
  bloques/Form XObjects), y cada tag del texto se guarda con su posición (``Anchor``). Sin red
  ni IA.
- **PDF escaneado** (sin texto): se renderiza tal cual; los tags no tienen posición. Se colocan
  a mano o, si el usuario lo activa, con IA (``locate.py``).
- **Imagen** (PNG, JPEG, WebP, GIF): se guarda tal cual como fondo.

Las posiciones son fracciones de la página (0..1, origen arriba a la izquierda) en la página
tal como se ve (con su rotación), así no dependen de la resolución del render.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.plant_import.pdf_reader import (
    BUBBLE_CONFIDENCE,
    _bubbles,
    _open,
    _png_gray,
    page_boxes,
)
from app.plant_import.sources import is_tag, shape_confidence
from app.synoptic.models import Anchor, DrawingKind
from app.tabular import TableFormatError

MAX_RENDER_PX = 2400  # lado mayor del fondo renderizado
MAX_ANCHORS = 5000
IMAGE_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
}
_WORD_RE = re.compile(r"[^\s,;:()\[\]{}<>']+")
_TITLE_WORDS = frozenset(
    "DRAWING DWG DOC DOCUMENT REV REVISION SHEET HOJA PLANO FECHA DATE SCALE ESCALA "
    "PROJECT PROYECTO DIBUJADO DRAWN CHECKED REVISADO APPROVED APROBADO".split()
)


@dataclass
class Drawing:
    kind: DrawingKind
    media_type: str
    background: bytes  # sin texto si se pudo borrar; si no, el plano tal cual
    background_text: bytes | None  # con texto (solo PDF vectorial)
    width_px: int = 0  # 0 en imágenes (el navegador conoce su tamaño)
    height_px: int = 0
    page: int = 1
    page_count: int = 1
    anchors: list[Anchor] = field(default_factory=list)


# --------------------------------------------------------------------------- coordenadas
class _Frame:
    """Pasa puntos PDF (origen abajo a la izquierda, sin rotar) a fracciones de la página vista."""

    def __init__(self, page: Any) -> None:
        left, bottom, right, top = page.get_cropbox()
        self.left, self.bottom = left, bottom
        self.width = max(right - left, 1e-6)
        self.height = max(top - bottom, 1e-6)
        self.rotation = int(page.get_rotation()) % 360

    def point(self, x: float, y: float) -> tuple[float, float]:
        u = (x - self.left) / self.width
        v = 1 - (y - self.bottom) / self.height
        if self.rotation == 90:  # giro horario al mostrar
            u, v = 1 - v, u
        elif self.rotation == 180:
            u, v = 1 - u, 1 - v
        elif self.rotation == 270:
            u, v = v, 1 - u
        return min(max(u, 0.0), 1.0), min(max(v, 0.0), 1.0)

    def size(self, w: float, h: float) -> tuple[float, float]:
        fw, fh = w / self.width, h / self.height
        return (fh, fw) if self.rotation in (90, 270) else (fw, fh)


def _anchor(
    frame: _Frame, tag: str, left: float, bottom: float, right: float, top: float, conf: float
) -> Anchor:
    x, y = frame.point((left + right) / 2, (bottom + top) / 2)
    w, h = frame.size(right - left, top - bottom)
    return Anchor(
        tag=tag[:80],
        x=x,
        y=y,
        w=min(w, 1.0),
        h=min(h, 1.0),
        source="text",
        confidence=round(min(max(conf, 0.0), 1.0), 2),
    )


def page_anchors(page: Any) -> tuple[list[Anchor], int]:
    """Tags con forma de tag de la página y su posición; también el nº de textos."""
    boxes = page_boxes(page)
    frame = _Frame(page)
    found: list[Anchor] = []
    for box in boxes:
        text = box.text
        words = _WORD_RE.findall(text)
        title = any(w.upper().rstrip(".") in _TITLE_WORDS for w in words)
        start = 0
        n = max(len(text), 1)
        for word in words:
            pos = text.find(word, start)
            start = pos + len(word) if pos >= 0 else start
            tag = word.strip(".-_")
            if not is_tag(tag):
                continue
            conf = shape_confidence(tag) * (0.5 if title else 1.0)
            # posición de la palabra dentro del trozo de texto, en proporción a sus caracteres
            if pos >= 0 and len(words) > 1:
                span = box.right - box.left
                left = box.left + span * pos / n
                right = box.left + span * (pos + len(word)) / n
            else:
                left, right = box.left, box.right
            found.append(_anchor(frame, tag, left, box.bottom, right, box.top, conf))
    for tag, letters, number in _bubbles(boxes):
        if is_tag(tag):
            found.append(
                _anchor(
                    frame,
                    tag,
                    min(letters.left, number.left),
                    min(letters.bottom, number.bottom),
                    max(letters.right, number.right),
                    max(letters.top, number.top),
                    BUBBLE_CONFIDENCE,
                )
            )
    # un tag puede salir varias veces (en el dibujo y en una tabla): se queda el más fiable y,
    # a igualdad, el de letra más grande
    best: dict[str, Anchor] = {}
    for a in found:
        key = a.tag.upper()
        old = best.get(key)
        if old is None or (a.confidence, a.h) > (old.confidence, old.h):
            best[key] = a
    return list(best.values())[:MAX_ANCHORS], len(boxes)


# --------------------------------------------------------------------------- render
def _render_png(page: Any, scale: float) -> tuple[bytes, int, int]:
    bitmap = page.render(scale=scale, grayscale=True)
    try:
        width, height, stride = bitmap.width, bitmap.height, bitmap.stride
        buf = bytes(bitmap.buffer)
    finally:
        bitmap.close()
    return _png_gray(width, height, stride, buf), width, height


def remove_text_objects(page: Any) -> int:
    """Quita del PDF en memoria todos los objetos de texto de la página (también los que están
    dentro de bloques). Devuelve cuántos ha quitado."""
    import pypdfium2.raw as pdfium_c  # type: ignore[import-untyped]

    objs = list(page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_TEXT]))
    removed = 0
    for obj in objs:
        container = getattr(obj, "container", None)
        if container is None:
            page.remove_obj(obj)
            obj.close()
        else:
            if not pdfium_c.FPDFFormObj_RemoveObject(container.raw, obj.raw):
                continue
            pdfium_c.FPDFPageObj_Destroy(obj.raw)
        removed += 1
    if removed:
        page.gen_content()
    return removed


def from_pdf(name: str, data: bytes, page_no: int = 1, max_px: int = MAX_RENDER_PX) -> Drawing:
    doc = _open(name, data)
    try:
        n_pages = len(doc)
        if not 1 <= page_no <= n_pages:
            raise TableFormatError(
                f"{name}: el PDF tiene {n_pages} página(s); no existe la {page_no}"
            )
        page = doc[page_no - 1]
        try:
            anchors, n_texts = page_anchors(page)
            w_pt, h_pt = page.get_size()
            scale = max_px / max(w_pt, h_pt, 1.0)
            with_text, width, height = _render_png(page, scale)
            if n_texts == 0:
                return Drawing(
                    "pdf_raster", "image/png", with_text, None, width, height, page_no, n_pages
                )
            remove_text_objects(page)
            clean, _, _ = _render_png(page, scale)
        finally:
            page.close()
    finally:
        doc.close()
    return Drawing(
        "pdf_vector", "image/png", clean, with_text, width, height, page_no, n_pages, anchors
    )


def from_file(name: str, data: bytes, page_no: int = 1) -> Drawing:
    ext = name.lower().rsplit(".", 1)[-1] if "." in name else ""
    if ext == "pdf" or data.startswith(b"%PDF"):
        return from_pdf(name, data, page_no)
    if ext in IMAGE_TYPES:
        return Drawing("image", IMAGE_TYPES[ext], data, None)
    raise TableFormatError(
        f"{name}: el sinóptico admite el P&ID en PDF o como imagen (PNG, JPEG, WebP, GIF)"
    )


__all__ = [
    "IMAGE_TYPES",
    "MAX_RENDER_PX",
    "Drawing",
    "from_file",
    "from_pdf",
    "page_anchors",
    "remove_text_objects",
]
