"""PDF reading. PyMuPDF is used when installed; pypdf is the fallback."""
from __future__ import annotations

import math
from pathlib import Path

from .domain import sha256_bytes


def text_hash(text: str) -> str:
    return sha256_bytes(" ".join(text.split()).encode())


def read_pdf(path: Path, max_pages: int) -> dict:
    """Return structure facts. Page text is hashed and counted, never returned."""
    try:
        import pymupdf
    except ImportError:
        return _read_pypdf(path, max_pages)
    return _read_pymupdf(pymupdf, path, max_pages)


def _page(text: str, width: float, height: float, images: int, rotated: bool, marks: str) -> dict:
    return {"chars": len(text.strip()), "text_sha256": text_hash(text),
            "size_pt": [round(width, 1), round(height, 1)], "images": images,
            "rotated_text": rotated,
            "watermark_keywords": any(k in marks.upper() for k in
                                      ("CONFIDENTIAL", "DO NOT COPY", "CENTRE COPY", "WATERMARK"))}


def _read_pymupdf(pymupdf, path: Path, max_pages: int) -> dict:
    with pymupdf.open(path) as doc:
        out = {"backend": "PyMuPDF", "encrypted": bool(doc.needs_pass)}
        if doc.needs_pass:
            return out
        out["page_count"] = doc.page_count
        out["metadata"] = {k: str(v) for k, v in (doc.metadata or {}).items()
                           if v and k not in ("format", "encryption")}
        out["embedded_files"] = doc.embfile_count()
        pages = []
        for i in range(min(doc.page_count, max_pages)):
            page = doc[i]
            text = page.get_text()
            rotated = any(abs(line["dir"][1]) > 0.1
                          for block in page.get_text("dict")["blocks"]
                          for line in block.get("lines", []))
            pages.append(_page(text, page.rect.width, page.rect.height,
                               len(page.get_images()), rotated, text))
        out["pages"] = pages
        return out


def _read_pypdf(path: Path, max_pages: int) -> dict:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    out = {"backend": "pypdf", "encrypted": reader.is_encrypted}
    if reader.is_encrypted:
        return out
    out["page_count"] = len(reader.pages)
    out["metadata"] = {k.lstrip("/"): str(v) for k, v in (reader.metadata or {}).items() if v}
    out["embedded_files"] = len(list(reader.attachments))
    pages = []
    for page in reader.pages[:max_pages]:
        angles: list[float] = []

        def visit(text, cm, tm, font, size):
            if text.strip():
                # angle of the text baseline after both transforms
                x = tm[0] * cm[0] + tm[1] * cm[2]
                y = tm[0] * cm[1] + tm[1] * cm[3]
                angles.append(math.degrees(math.atan2(y, x)))

        text = page.extract_text(visitor_text=visit) or ""
        resources = page.get("/Resources")
        xobjects = resources.get_object().get("/XObject") if resources else None
        images = 0
        if xobjects:
            images = sum(1 for o in xobjects.get_object().values()
                         if o.get_object().get("/Subtype") == "/Image")
        pages.append(_page(text, float(page.cropbox.width), float(page.cropbox.height),
                           images, any(abs(a) > 5 for a in angles), text))
    out["pages"] = pages
    return out
