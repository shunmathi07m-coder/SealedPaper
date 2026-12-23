"""Document analysis. Every check states whether it was performed."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .config import Settings
from .domain import Assignment
from .pdf_backend import read_pdf


def check(name: str, performed: bool, detail: str, flag: str | None = None,
          strength: str = "indicative") -> dict:
    """flag names a sign of alteration; strength is 'observed' or 'indicative'."""
    return {"name": name, "performed": performed, "detail": detail,
            "flag": flag, "strength": strength if flag else None}


def analyse(path: Path, media_type: str, settings: Settings) -> dict:
    result = {"media_type": media_type, "checks": [], "document": {}}
    try:
        if media_type == "application/pdf":
            _pdf(path, settings, result)
        else:
            _image(path, result)
    except Exception as exc:   # hostile or damaged input must not abort the investigation
        result["checks"].append(check("document_parsing", False,
                                      f"could not be parsed ({type(exc).__name__})"))
    return result


def _pdf(path: Path, settings: Settings, result: dict) -> None:
    raw = path.read_bytes()
    info = read_pdf(path, settings.max_pages)
    result["document"] = info
    add = result["checks"].append
    if info["encrypted"]:
        add(check("structure", False, "PDF is encrypted; content checks were not possible"))
        return
    pages, meta = info["pages"], info["metadata"]
    add(check("structure", True, f"{info['page_count']} page(s), {info['embedded_files']} "
              f"embedded file(s), parsed with {info['backend']}"))
    if info["page_count"] > len(pages):
        add(check("page_limit", False, f"only the first {len(pages)} pages were analysed"))
    revisions = raw.count(b"%%EOF")
    add(check("incremental_updates", True, f"{revisions} end-of-file marker(s)",
              "possible_incremental_edit" if revisions > 1 else None))
    descriptive = [k for k in meta if k.lower() in
                   ("title", "author", "creator", "subject", "creationdate", "moddate")]
    add(check("metadata", True, f"fields present: {', '.join(sorted(meta)) or 'none'}",
              None if descriptive else "metadata_absent_or_removed"))
    image_only = [i + 1 for i, p in enumerate(pages) if p["chars"] == 0 and p["images"]]
    add(check("text_extraction", True,
              f"{sum(p['chars'] for p in pages)} characters (content not retained)"))
    add(check("image_content", True, f"image-only pages: {image_only or 'none'}",
              "image_conversion_or_scan" if image_only else None))
    marked = [i + 1 for i, p in enumerate(pages) if p["rotated_text"] or p["watermark_keywords"]]
    add(check("visible_watermark", True,
              f"rotated text or watermark wording on pages: {marked or 'none'}; "
              "image-based watermarks are not detected by this check"))


def _jpeg_quality(im: Image.Image) -> int | None:
    """Rough inverse of the libjpeg scaling of the standard luminance table."""
    tables = getattr(im, "quantization", None)
    if not tables:
        return None
    scale = sum(tables[0]) / 3688 * 100   # 3688: sum of the standard table
    q = (200 - scale) / 2 if scale <= 100 else 5000 / scale
    return int(max(1, min(100, round(q))))


def _image(path: Path, result: dict) -> None:
    add = result["checks"].append
    with Image.open(path) as im:
        width, height, fmt = im.width, im.height, im.format
        frames = getattr(im, "n_frames", 1)
        exif = len(im.getexif())
        quality = _jpeg_quality(im) if fmt == "JPEG" else None
        gray = np.array(im.convert("L"))
    result["document"] = {"page_count": frames, "width_px": width, "height_px": height,
                          "format": fmt, "exif_fields": exif}
    add(check("structure", True, f"{fmt} {width}x{height}, {frames} frame(s)"))
    add(check("metadata", True, f"{exif} EXIF field(s); values are not copied into findings",
              None if exif else "metadata_absent_or_removed"))
    if quality is None:
        add(check("compression", False, "no JPEG quantisation table to estimate from"))
    else:
        add(check("compression", True, f"estimated JPEG quality {quality}",
                  "lossy_recompression" if quality < 85 else None))
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    noise = float(np.mean(np.abs(gray.astype(float) - cv2.medianBlur(gray, 3))))
    degraded = sharpness < 100 or noise > 4
    add(check("print_scan_degradation", True,
              f"sharpness {sharpness:.0f}, noise {noise:.2f} (uncalibrated heuristic)",
              "possible_print_scan_or_camera_degradation" if degraded else None))
    _outline(gray, add)
    add(check("text_extraction", False, "OCR text is not extracted from images"))


def _outline(gray: np.ndarray, add) -> None:
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150)
    contours, _ = cv2.findContours(cv2.dilate(edges, None), cv2.RETR_EXTERNAL,
                                   cv2.CHAIN_APPROX_SIMPLE)
    frame = gray.shape[0] * gray.shape[1]
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:3]:
        quad = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
        if len(quad) == 4 and 0.25 * frame < cv2.contourArea(quad) < 0.97 * frame:
            add(check("page_outline", True, "a page-like quadrilateral with surrounding "
                      "background was found", "photographed_page"))
            return
    ratio = max(gray.shape) / min(gray.shape)
    add(check("page_outline", True, f"no page boundary found; aspect ratio {ratio:.2f} "
              "(A4 is 1.41)", "possible_cropping" if abs(ratio - 1.414) > 0.12 else None))


def compare_with_reference(result: dict, file_sha256: str, ref: Assignment) -> list[dict]:
    """Checks that need the registered copy of the paper."""
    out = []
    if ref.distributed_sha256:
        same = file_sha256 == ref.distributed_sha256.lower()
        out.append(check("file_hash_vs_registered_copy", True,
                         "byte-identical to the registered copy" if same else
                         "differs from the registered copy (expected for scans, photos or re-saves)",
                         None if same else "not_byte_identical", "observed"))
        if same:
            return out
    else:
        out.append(check("file_hash_vs_registered_copy", False, "no registered file hash"))
    pages = result["document"].get("pages")
    if not pages or not ref.page_text_sha256:
        out.append(check("page_sequence", False, "needs a text PDF and registered page hashes"))
    else:
        order = [ref.page_text_sha256.index(p["text_sha256"]) + 1
                 if p["chars"] and p["text_sha256"] in ref.page_text_sha256 else None
                 for p in pages]
        known = [n for n in order if n]
        flags = []
        if len(pages) < len(ref.page_text_sha256) and known:
            flags.append("page_extraction")
        if known != sorted(known):
            flags.append("page_reordering")
        if None in order:
            flags.append("page_content_differs")
        detail = f"registered page number for each uploaded page: {order}"
        out.extend(check("page_sequence", True, detail, f, "observed")
                   for f in flags or [None])
    if not pages or not ref.page_sizes_pt:
        out.append(check("page_dimensions", False, "needs a PDF and registered page sizes"))
    else:
        smaller = any(all(p["size_pt"][0] < w - 2 or p["size_pt"][1] < h - 2
                          for w, h in ref.page_sizes_pt) for p in pages)
        out.append(check("page_dimensions", True, "compared with registered page sizes",
                         "cropping" if smaller else None, "observed"))
    return out
