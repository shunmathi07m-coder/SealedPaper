"""Measure attribution outcomes across PDF modifications.

    python -m experiments.run_experiments                 # all attacks (resumes if interrupted)
    python -m experiments.run_experiments --fresh         # discard earlier results
    python -m experiments.run_experiments --only crop     # names containing "crop"
"""
from __future__ import annotations

import argparse
import json
import platform
import random
import time
from pathlib import Path

import numpy as np
import pymupdf

from examples.make_sample_original import build
from experiments import attacks as A
from sealedpaper_fingerprinting.tokens import sha256_hex
from sealedpaper_fingerprinting.verification import Candidate, VerificationEngine
from sealedpaper_fingerprinting.watermark import WatermarkConfig, apply_watermark

SECRET = b"experiment-only-secret-not-for-production-use!"
CENTRES, PAGES = 8, 2
TARGETS = (0, 2, 5, 7)
OUT = Path(__file__).parent / "results"

ATTACKS = {
    "unmodified": lambda d: d,
    "pdf_compression": A.compress,
    "metadata_removal": A.strip_metadata,
    "page_extraction": lambda d: A.select_pages(d, [1]),
    "page_reordering": lambda d: A.select_pages(d, [1, 0]),
    "cropbox_crop_8pct": lambda d: A.crop_box(d, 0.08),
    "image_150dpi_q80": A.rasterise,
    "image_100dpi_q60": lambda d: A.rasterise(d, 100, 60),
    "image_72dpi_q50": lambda d: A.rasterise(d, 72, 50),
    "raster_crop_3pct": lambda d: A.raster_crop(d, 0.03),
    "raster_crop_8pct": lambda d: A.raster_crop(d, 0.08),
    "raster_crop_15pct": lambda d: A.raster_crop(d, 0.15),
    "raster_crop_22pct": lambda d: A.raster_crop(d, 0.22),
    "sim_print_scan_light": lambda d: A.print_scan(d, "light"),
    "sim_print_scan_moderate": lambda d: A.print_scan(d, "moderate"),
    "sim_print_scan_heavy": lambda d: A.print_scan(d, "heavy"),
    "sim_photo_perspective": A.photo_perspective,
    "rotate_90": A.rotate_90,
    "background_cleanup": A.background_cleanup,
}


def make_corpus():
    rng = random.Random(7)
    corpus = []
    for name, figure in (("text", False), ("figure", True)):
        original = build(PAGES, figure)
        candidates, copies = [], []
        for i in range(CENTRES + 1):  # the last copy is deliberately NOT registered
            code = f"{rng.getrandbits(64):016x}"
            tracking = f"SP-{i:05d}-{len(corpus):05d}"
            data, pages, _ = apply_watermark(original, secret=SECRET, code=code,
                                             tracking_code=tracking, config=WatermarkConfig())
            candidates.append(Candidate(f"{name}-{i}", code, tracking, f"paper-{name}", "exam-1",
                                        f"centre-{i}", sha256_hex(data), pages))
            copies.append(data)
        corpus.append((original, candidates[:CENTRES], copies))
    return corpus


def evaluate(engine, corpus, attack) -> dict:
    r = {"correct": 0, "wrong": 0, "not_attributed": 0, "positives": 0,
         "pattern_correct": 0, "false_attributions": 0, "negatives": 0}
    start = time.time()
    for original, candidates, copies in corpus:
        for t in TARGETS:
            report = engine.analyse(attack(copies[t]), candidates)
            r["positives"] += 1
            if report["centre_id"] is None:
                r["not_attributed"] += 1
            elif report["centre_id"] == candidates[t].centre_id:
                r["correct"] += 1
                r["pattern_correct"] += "forensic_dot_pattern" in report["detection_method"]
            else:
                r["wrong"] += 1
        for negative in (original, copies[-1]):  # unmarked original and unregistered copy
            report = engine.analyse(attack(negative), candidates)
            r["negatives"] += 1
            r["false_attributions"] += report["centre_id"] is not None
    r["seconds_per_document"] = round((time.time() - start) / (r["positives"] + r["negatives"]), 1)
    return r


def collusion(engine, corpus) -> dict:
    """Two centres cooperate: splice pages, or average their scans."""
    out = {"splice_two_copies": [], "average_two_copies": []}
    for _, candidates, copies in corpus:
        a, b = copies[0], copies[5]
        doc = pymupdf.open()
        with pymupdf.open(stream=a) as da, pymupdf.open(stream=b) as db:
            doc.insert_pdf(da, from_page=0, to_page=0)
            doc.insert_pdf(db, from_page=1, to_page=1)
        spliced = doc.tobytes()
        with pymupdf.open(stream=b) as db:
            other = [np.frombuffer(p.get_pixmap(dpi=150, colorspace=pymupdf.csGRAY).samples, np.uint8) for p in db]
        averaged = A.rasterise(a, transform=lambda img, n: (
            (img.astype(np.uint16) + other[n].reshape(img.shape)) // 2).astype(np.uint8))
        for name, data in (("splice_two_copies", spliced), ("average_two_copies", averaged)):
            r = engine.analyse(data, candidates)
            out[name].append({"outcome": r["outcome"], "attributed_to": r["centre_id"]})
    return out


def write_markdown(results: dict) -> None:
    lines = ["# Evaluation results (generated by experiments/run_experiments.py)", "",
             f"Environment: Python {platform.python_version()}, PyMuPDF {pymupdf.__version__}, "
             f"{CENTRES} registered centres, {PAGES}-page papers, 2 layouts, {len(TARGETS)} targets per layout.",
             "Print-scan and photo rows are software simulations, not physical tests. "
             "Samples are small; do not read them as population detection rates.", "",
             "| Modification | Correct | Wrong | Not attributed | Correct with dot pattern | "
             "False attributions on negatives | s/doc |", "|---|---|---|---|---|---|---|"]
    for name in ATTACKS:
        if name in results:
            r = results[name]
            lines.append(f"| {name} | {r['correct']}/{r['positives']} | {r['wrong']} | {r['not_attributed']} | "
                         f"{r['pattern_correct']}/{r['positives']} | {r['false_attributions']}/{r['negatives']} | "
                         f"{r['seconds_per_document']} |")
    if "collusion" in results:
        lines += ["", "## Collusion (one trial per layout)", ""]
        for name, trials in results["collusion"].items():
            lines.append(f"- {name}: " + "; ".join(
                f"{t['outcome']} (attributed: {t['attributed_to']})" for t in trials))
    (OUT / "RESULTS.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--fresh", action="store_true")
    args = ap.parse_args()
    OUT.mkdir(exist_ok=True)
    path = OUT / "results.json"
    results = {} if args.fresh or not path.exists() else json.loads(path.read_text())
    engine = VerificationEngine(SECRET, max_raster_pages=PAGES)
    corpus = make_corpus()
    todo = [n for n in [*ATTACKS, "collusion"] if args.only in n and n not in results]
    for name in todo:
        results[name] = collusion(engine, corpus) if name == "collusion" else evaluate(engine, corpus, ATTACKS[name])
        path.write_text(json.dumps(results, indent=2))
        write_markdown(results)
        print(name, results[name], flush=True)
    write_markdown(results)


if __name__ == "__main__":
    main()
