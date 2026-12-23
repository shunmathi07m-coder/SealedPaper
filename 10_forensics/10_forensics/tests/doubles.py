"""TEST DOUBLES for the Account 8 and Account 9 modules. Never use in production.

The sample verifier reads a visible 'SAMPLE-FP:<id>' marker (PDF keywords or a QR
code). It is not a fingerprinting engine.
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from forensics.domain import (Assignment, ChainRecord, Commitment, Detection,
                              FingerprintResult)

NOTE = "SAMPLE DATA: produced with test doubles, not the Account 8/9 modules."
MARK = "SAMPLE-FP:"


class SampleFingerprint:
    report_banner = "SAMPLE REPORT: simulated fingerprint and blockchain data, not evidence"

    def __init__(self, registry: Path):
        data = json.loads(Path(registry).read_text())
        self.rows = [Assignment(
            **{**a, "page_text_sha256": tuple(a["page_text_sha256"]),
               "page_sizes_pt": tuple(map(tuple, a["page_sizes_pt"])),
               "commitments": tuple(Commitment(**c) for c in a["commitments"])})
            for a in data["assignments"]]

    def verify(self, file_path, media_type):
        found = None
        if media_type == "application/pdf":
            from pypdf import PdfReader
            keywords = str((PdfReader(str(file_path)).metadata or {}).get("/Keywords", ""))
            if keywords.startswith(MARK):
                found = Detection(keywords[len(MARK):], "sample PDF keyword marker", 0.98, True)
        else:
            with Image.open(file_path) as im:
                gray = np.array(im.convert("L"))
            text, _, _ = cv2.QRCodeDetector().detectAndDecode(gray)
            if text.startswith(MARK):
                found = Detection(text[len(MARK):], "sample QR marker", 0.75, None,
                                  ("Read from a photograph of one page only.",))
        return FingerprintResult(True, (found,) if found else (), (NOTE,))

    def find_assignments(self, fingerprint_id):
        return [a for a in self.rows if a.fingerprint_id == fingerprint_id]


class SampleChain:
    def __init__(self, ledger: Path):
        self.records = json.loads(Path(ledger).read_text())

    def get_record(self, record_type, reference_id):
        r = self.records.get(f"{record_type}:{reference_id}")
        return ChainRecord(**r) if r else None
