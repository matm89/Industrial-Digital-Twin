"""PDF mínimos para los tests del lector de P&ID (texto Helvetica en posiciones dadas)."""

from collections.abc import Sequence

Text = tuple[float, float, float, str]  # x, y (pt, origen abajo a la izquierda), tamaño, texto


def make_pdf(pages: Sequence[Sequence[Text]], size: tuple[float, float] = (842, 595)) -> bytes:
    """PDF con una página por lista de textos. Sin textos, una página en blanco (como un plano
    escaneado o con el texto convertido en líneas)."""
    objects: list[bytes] = []
    n = len(pages)
    # 1 catálogo, 2 páginas, 3 fuente, luego (página, contenido) por cada una
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, texts in enumerate(pages):
        ops = []
        for x, y, s, t in texts:
            esc = t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"BT /F1 {s} Tf {x} {y} Td ({esc}) Tj ET")
        stream = "\n".join(ops).encode("latin-1")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {size[0]} {size[1]}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode()
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for k, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{k} 0 obj\n".encode() + obj + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)
