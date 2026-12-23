"""Keyed dot-pattern watermark and correlation detector.

Technique: non-blind spread-spectrum style detection. Each fingerprint keys a pseudo-random
dot pattern (one faint dot per grid cell, in one of four positions). Detection computes the
normalised cross-correlation (OpenCV matchTemplate) between the suspect page and the pattern
of every registered fingerprint, and compares it with unregistered "decoy" patterns, which
estimate the score expected by chance for that particular page.
"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

import cv2
import numpy as np
import pymupdf

from .tokens import pattern_bytes

CELL = 8.0          # grid pitch, PDF points
DOT = 3.0           # dot side, points
GRID_MAX = 256      # covers pages up to 2048 pt
DPI = 100
PX = DPI / 72.0
TILE = (150, 260, 450, 560)   # reference region (points) used as the detection template
SEARCH_MARGIN = 120           # points of translation (cropping / scan offset) tolerated
A4_WIDTH = 595.0
SCALE_JITTER = (-0.0225, -0.015, -0.0075, 0.0, 0.0075, 0.015, 0.0225)
N_DECOYS = 16

# Decision thresholds, calibrated with experiments/run_experiments.py (see README).
MIN_SCORE = 0.07
MIN_Z = 6.0
MIN_SEPARATION = 0.5


def stamp_pdf(secret: bytes, code: str, width: float, height: float, opacity: float) -> pymupdf.Document:
    """One-page vector stamp holding the pattern for a page of the given size."""
    raw = np.frombuffer(pattern_bytes(secret, code, GRID_MAX * GRID_MAX), np.uint8)
    cells = (raw & 3).reshape(GRID_MAX, GRID_MAX)
    doc = pymupdf.open()
    page = doc.new_page(width=width, height=height)
    shape = page.new_shape()
    for row in range(min(GRID_MAX, math.ceil(height / CELL))):
        for col in range(min(GRID_MAX, math.ceil(width / CELL))):
            q = int(cells[row, col])
            x = col * CELL + 0.5 + (q % 2) * 4.0
            y = row * CELL + 0.5 + (q // 2) * 4.0
            shape.draw_rect(pymupdf.Rect(x, y, x + DOT, y + DOT))
    shape.finish(color=None, fill=(0, 0, 0), fill_opacity=opacity)
    shape.commit()
    return doc


def render_gray(page: pymupdf.Page) -> np.ndarray:
    pix = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : pix.width].copy()


def _preprocess(gray: np.ndarray) -> np.ndarray:
    """Keep faint marks, mask printed content, remove slow background variation."""
    dark = cv2.dilate((gray < 150).astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    ink = np.minimum(255.0 - gray.astype(np.float32), 70.0)
    ink[dark] = 0
    out = ink - cv2.boxFilter(ink, -1, (15, 15))
    out[dark] = 0
    return out


def _template(secret: bytes, code: str) -> np.ndarray:
    with stamp_pdf(secret, code, A4_WIDTH, 842, 0.13) as doc:
        img = _preprocess(render_gray(doc[0]))
    x0, y0, x1, y1 = (int(round(v * PX)) for v in TILE)
    return img[y0:y1, x0:x1].copy()


def _skew_angle(gray: np.ndarray) -> float:
    """Estimate page skew from the sharpness of the horizontal projection profile."""
    small = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    ink = (small < 150).astype(np.uint8)
    if ink.sum() < 200:
        return 0.0
    h, w = ink.shape

    def sharpness(a: float) -> float:
        m = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1.0)
        rows = cv2.warpAffine(ink, m, (w, h), flags=cv2.INTER_NEAREST).sum(axis=1, dtype=np.float64)
        return float(np.square(np.diff(rows)).sum())

    base = sharpness(0.0)
    best = max(np.arange(-3, 3.01, 0.25), key=sharpness)
    return float(best) if sharpness(best) > base * 1.02 else 0.0


def _variants(page: pymupdf.Page) -> list[np.ndarray]:
    """Geometry hypotheses for a suspect page: physical size or A4-width, scale and skew."""
    gray = render_gray(page)
    angle = _skew_angle(gray)
    angles = [0.0] if angle == 0.0 else [angle - 0.25, angle, angle + 0.25]
    bases = [1.0]
    to_a4 = A4_WIDTH / page.rect.width
    if abs(to_a4 - 1) > 0.02:
        bases.append(to_a4)
    x0, y0, x1, y1 = TILE
    wx0, wy0 = int((x0 - SEARCH_MARGIN) * PX), int((y0 - SEARCH_MARGIN) * PX)
    wx1, wy1 = int((x1 + SEARCH_MARGIN) * PX), int((y1 + SEARCH_MARGIN) * PX)
    out = []
    for a in angles:
        rotated = gray
        if a:
            h, w = gray.shape
            m = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1.0)
            rotated = cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
        for base in bases:
            for jitter in SCALE_JITTER:
                s = base * (1 + jitter)
                img = rotated if s == 1 else cv2.resize(
                    rotated, None, fx=s, fy=s, interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
                out.append(_preprocess(img)[wy0:wy1, wx0:wx1])
    return out


def _score(variants: list[np.ndarray], template: np.ndarray) -> float:
    best = 0.0
    th, tw = template.shape
    for img in variants:
        if img.shape[0] < th or img.shape[1] < tw:
            continue
        res = cv2.matchTemplate(img, template, cv2.TM_CCOEFF_NORMED)
        res = res[np.isfinite(res)]
        if res.size:
            best = max(best, float(res.max()))
    return best if best <= 1.0001 else 0.0


@dataclass
class PageDetection:
    page_number: int
    code: str | None
    best_score: float
    z_score: float
    separation: float


class RasterDetector:
    def __init__(self, secret: bytes):
        self.secret = secret
        self._cache: dict[str, np.ndarray] = {}

    def _tpl(self, code: str) -> np.ndarray:
        if code not in self._cache:
            if len(self._cache) >= 2048:
                self._cache.clear()
            self._cache[code] = _template(self.secret, code)
        return self._cache[code]

    def detect_page(self, page: pymupdf.Page, codes: list[str]) -> PageDetection:
        variants = _variants(page)
        decoys = [hashlib.sha256(f"decoy-{i}".encode()).hexdigest()[:16] for i in range(N_DECOYS)]
        null = np.array([_score(variants, self._tpl(c)) for c in decoys])
        scored = sorted(((_score(variants, self._tpl(c)), c) for c in codes), reverse=True)
        if not scored:
            return PageDetection(page.number + 1, None, 0.0, 0.0, 0.0)
        best, code = scored[0]
        mean, std = float(null.mean()), max(float(null.std()), 0.006)
        z = (best - mean) / std
        runner_up = max(scored[1][0] if len(scored) > 1 else mean, mean)
        separation = (best - runner_up) / (best - mean) if best - mean > 1e-6 else 0.0
        hit = best >= MIN_SCORE and z >= MIN_Z and separation >= MIN_SEPARATION
        return PageDetection(page.number + 1, code if hit else None,
                             round(best, 4), round(z, 2), round(separation, 3))
