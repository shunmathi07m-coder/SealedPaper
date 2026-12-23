"""Regenerate examples/samples: original, two centre copies and verification reports.

    python -m examples.make_samples
Uses a PUBLIC demo secret and an in-memory database; never reuse the secret.
"""
import json
import shutil
import tempfile
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from examples.make_sample_original import build
from experiments import attacks
from sealedpaper_fingerprinting.config import Settings
from sealedpaper_fingerprinting.models import Base
from sealedpaper_fingerprinting.service import FingerprintService

DEMO_SECRET = b"PUBLIC-DEMO-SECRET-do-not-use-in-production!"
OUT = Path(__file__).parent / "samples"


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    original = build()
    (OUT / "sample_original.pdf").write_bytes(original)
    with tempfile.TemporaryDirectory() as tmp, Session(engine, expire_on_commit=False) as db:
        service = FingerprintService(db, Settings(secret=DEMO_SECRET, storage_dir=Path(tmp)))
        copies = {}
        for centre in ("CENTRE-A", "CENTRE-B"):
            _, copies[centre], _ = service.distribute(
                original, actor="demo-admin", paper_id="PAPER-1", exam_id="EXAM-1",
                centre_id=centre, distribution_id="DIST-1", generation_id="GEN-1")
            (OUT / f"fingerprinted_{centre}.pdf").write_bytes(copies[centre])
        leaked = attacks.rasterise(attacks.select_pages(copies["CENTRE-B"], [1]), 100, 60)
        cases = {"exact_copy_A": copies["CENTRE-A"], "leaked_page_image_B": leaked,
                 "unmarked_original": original}
        (OUT / "leaked_page_image_B.pdf").write_bytes(leaked)
        for name, data in cases.items():
            report = service.verify(data, "demo-investigator").report
            (OUT / f"report_{name}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            print(name, report["outcome"], report["centre_id"], report["confidence_score"])


if __name__ == "__main__":
    main()
