"""Regenerate samples/ (needs poppler's pdftoppm). Run: python -m scripts.make_samples"""
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import cv2
import numpy as np
from pypdf import PdfReader, PdfWriter
from reportlab.graphics import renderPDF
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from forensics.config import Settings
from forensics.domain import Principal
from forensics.pdf_backend import read_pdf
from forensics.repository import InMemoryRepository
from forensics.service import InvestigationService
from tests.doubles import MARK, SampleChain, SampleFingerprint

ROOT = Path(__file__).resolve().parent.parent / "samples"
FP = "FP-SAMPLE-C017"


def paper(path: Path, fp: str | None):
    c = canvas.Canvas(str(path), pagesize=A4, invariant=1)
    c.setTitle("SAMPLE examination paper (fictitious)")
    c.setAuthor("SealedPaper sample generator")
    if fp:
        c.setKeywords(MARK + fp)
    for n in range(1, 4):
        c.setFont("Helvetica-Bold", 16)
        c.drawString(60, 780, f"SAMPLE PAPER - fictitious content - page {n}")
        c.setFont("Helvetica", 12)
        for q in range(1, 9):
            c.drawString(60, 740 - q * 40, f"Question {(n - 1) * 8 + q}: add {n * q} and {n + q}.")
        c.saveState()
        c.translate(300, 400)
        c.rotate(45)
        c.setFillGray(0.8)
        c.drawCentredString(0, 0, "CONFIDENTIAL CENTRE COPY")
        c.restoreState()
        if fp:
            qr = QrCodeWidget(MARK + fp)
            x0, y0, x1, y1 = qr.getBounds()
            d = Drawing(150, 150, transform=[150 / (x1 - x0), 0, 0, 150 / (y1 - y0), 0, 0])
            d.add(qr)
            renderPDF.draw(d, c, 390, 60)
        c.showPage()
    c.save()


def photograph(pdf: Path, out: Path):
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["pdftoppm", "-r", "100", "-f", "1", "-l", "1", "-png", "-singlefile",
                        str(pdf), f"{d}/p"], check=True)
        page = cv2.imread(f"{d}/p.png")
    h, w = page.shape[:2]
    canvas_w, canvas_h = w + 240, h + 240
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[130, 110], [w + 105, 130], [w + 120, h + 115], [112, h + 95]])
    photo = cv2.warpPerspective(page, cv2.getPerspectiveTransform(src, dst), (canvas_w, canvas_h),
                                borderValue=(55, 60, 70))
    cv2.imwrite(str(out), cv2.GaussianBlur(photo, (3, 3), 0), [cv2.IMWRITE_JPEG_QUALITY, 70])


def rewrite(source: Path, out: Path, order, fp):
    reader, writer = PdfReader(str(source)), PdfWriter()
    for i in order:
        writer.add_page(reader.pages[i])
    if fp:
        writer.add_metadata({"/Keywords": MARK + fp})
    with open(out, "wb") as f:
        writer.write(f)


def registry(original: Path):
    info = read_pdf(original, 10)
    digest = lambda s: hashlib.sha256(s.encode()).hexdigest()
    refs = {"paper_commitment": "PAPER-1", "question_bank_commitment": "BANK-1",
            "blueprint_commitment": "BLUEPRINT-1", "fingerprint_assignment": FP,
            "distribution_record": "DIST-17", "security_event": "EVENT-1"}
    commitments = [{"record_type": t, "reference_id": r,
                    "expected_sha256": digest(f"sample-manifest:{t}:{r}")}
                   for t, r in refs.items()]
    (ROOT / "registry.json").write_text(json.dumps({"assignments": [{
        "fingerprint_id": FP, "paper_id": "PAPER-1", "centre_id": "CENTRE-017",
        "exam_id": "EXAM-1", "generation_id": "GEN-1",
        "distributed_sha256": hashlib.sha256(original.read_bytes()).hexdigest(),
        "page_text_sha256": [p["text_sha256"] for p in info["pages"]],
        "page_sizes_pt": [p["size_pt"] for p in info["pages"]],
        "commitments": commitments, "distribution_consistent": True}]}, indent=2))
    (ROOT / "ledger.json").write_text(json.dumps({
        f"{c['record_type']}:{c['reference_id']}": {
            "sha256": c["expected_sha256"], "tx_hash": "0x" + digest("FAKE-TX" + c["record_type"]),
            "confirmations": 40, "block_number": 1000} for c in commitments}, indent=2))


def main():
    for sub in ("evidence", "reports", "findings"):
        shutil.rmtree(ROOT / sub, ignore_errors=True)
        (ROOT / sub).mkdir(parents=True)
    ev = ROOT / "evidence"
    original = ev / "01_registered_copy.pdf"
    paper(original, FP)
    rewrite(original, ev / "02_pages_extracted_reordered.pdf", [2, 0], FP)
    photograph(original, ev / "03_photographed_page.jpg")
    paper(ev / "04_no_fingerprint.pdf", None)
    registry(original)

    user = Principal("sample-investigator", frozenset({"investigator"}))
    with tempfile.TemporaryDirectory() as d:
        service = InvestigationService(
            Settings(storage_root=Path(d)), InMemoryRepository(),
            SampleFingerprint(ROOT / "registry.json"), SampleChain(ROOT / "ledger.json"))
        for path in sorted(ev.iterdir()):
            with path.open("rb") as f:
                inv = service.upload(user, path.name, f)
            result = service.analyse(user, inv["investigation_id"])
            rec = service.generate_report(user, inv["investigation_id"])
            data, _ = service.download_report(user, rec["report_id"])
            (ROOT / "reports" / f"{path.stem}_report.pdf").write_bytes(data)
            (ROOT / "findings" / f"{path.stem}.json").write_text(json.dumps(result, indent=2))
            a = result["assessment"]
            print(f"{path.name}: {a['outcome']} ({a['score']})",
                  sorted({c['flag'] for c in result['checks'] if c['flag']}))


if __name__ == "__main__":
    main()
