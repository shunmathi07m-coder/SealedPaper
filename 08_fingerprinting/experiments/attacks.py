"""PDF modifications used by the tests and the evaluation. All are simulations in software."""
from __future__ import annotations

import io

import cv2
import numpy as np
import pymupdf
from PIL import Image


def _bytes(doc: pymupdf.Document) -> bytes:
    return doc.tobytes(garbage=4, deflate=True)


def compress(data: bytes) -> bytes:
    with pymupdf.open(stream=data) as d:
        return d.tobytes(garbage=4, deflate=True, deflate_images=True, clean=True)


def strip_metadata(data: bytes) -> bytes:
    with pymupdf.open(stream=data) as d:
        d.set_metadata({})
        d.del_xml_metadata()
        return _bytes(d)


def select_pages(data: bytes, pages: list[int]) -> bytes:
    with pymupdf.open(stream=data) as d:
        d.select(pages)
        return _bytes(d)


def crop_box(data: bytes, fraction: float) -> bytes:
    """Viewer-level crop: hidden content remains in the file."""
    with pymupdf.open(stream=data) as d:
        for p in d:
            r = p.rect
            p.set_cropbox(pymupdf.Rect(r.width * fraction, r.height * fraction,
                                       r.width * (1 - fraction), r.height * (1 - fraction)))
        return _bytes(d)


def rasterise(data: bytes, dpi: int = 150, quality: int = 80, transform=None) -> bytes:
    """Render each page to a JPEG (optionally degraded) and rebuild an image-only PDF."""
    out = pymupdf.open()
    with pymupdf.open(stream=data) as d:
        for n, p in enumerate(d):
            pix = p.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
            img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width).copy()
            if transform:
                img = transform(img, n)
            buf = io.BytesIO()
            Image.fromarray(img).save(buf, "JPEG", quality=quality)
            h, w = img.shape
            page = out.new_page(width=w * 72 / dpi, height=h * 72 / dpi)
            page.insert_image(page.rect, stream=buf.getvalue())
    return _bytes(out)


def raster_crop(data: bytes, fraction: float) -> bytes:
    def crop(img, _):
        h, w = img.shape
        dy, dx = int(h * fraction), int(w * fraction)
        return img[dy:h - dy, dx:w - dx]
    return rasterise(data, transform=crop)


def print_scan(data: bytes, level: str) -> bytes:
    """SIMULATED print-and-scan: rotation, scale error, blur, tone shift and sensor noise."""
    angle, scale, sigma, noise, gain, gamma, q = {
        "light": (0.5, 1.005, 0.6, 3, 0.97, 1.0, 85),
        "moderate": (1.2, 0.99, 0.9, 7, 0.93, 1.15, 70),
        "heavy": (2.3, 1.035, 1.6, 14, 0.88, 1.5, 45),
    }[level]

    def degrade(img, n):
        rng = np.random.default_rng(1000 + n)
        h, w = img.shape
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, scale)
        m[:, 2] += (6, -9)
        x = cv2.warpAffine(img, m, (w, h), borderValue=255)
        x = cv2.GaussianBlur(x, (0, 0), sigma).astype(np.float32) / 255
        x = np.power(x, gamma) * 255 * gain + rng.normal(0, noise, x.shape)
        return np.clip(x, 0, 255).astype(np.uint8)
    return rasterise(data, dpi=150, quality=q, transform=degrade)


def photo_perspective(data: bytes) -> bytes:
    """SIMULATED hand-held photo: perspective distortion and uneven light. Not supported."""
    def warp(img, _):
        h, w = img.shape
        src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
        dst = np.float32([[w * .06, h * .03], [w * .93, h * .07], [w * .98, h * .96], [w * .02, h * .92]])
        x = cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (w, h), borderValue=255)
        return (x * np.linspace(0.75, 1.0, w)[None, :]).astype(np.uint8)
    return rasterise(data, transform=warp)


def background_cleanup(data: bytes) -> bytes:
    """Deliberate removal: rasterise and force every light pixel to white."""
    return rasterise(data, transform=lambda img, _: np.where(img > 190, 255, img).astype(np.uint8))


def rotate_90(data: bytes) -> bytes:
    return rasterise(data, transform=lambda img, _: np.rot90(img).copy())
