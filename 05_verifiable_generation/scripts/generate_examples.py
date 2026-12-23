"""Regenerate examples/ by running the real workflow with ephemeral keys (SQLite in memory).

The revealed values in the output are throwaway demo randomness, not secrets.
"""
import json
import pathlib
import sys
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from helpers import Harness  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from sealedpaper_vg import crypto, models  # noqa: E402
from sealedpaper_vg.verification import TrustAnchors, verify_bundle  # noqa: E402

engine = create_engine("sqlite://")
models.Base.metadata.create_all(engine)
with Session(engine, expire_on_commit=False) as session:
    h = Harness(session)
    h.full_run()
    pre_release = h.svc.public_manifest("GEN-1")
    h.release()
    bundle = h.svc.audit_bundle(h.auditor, "GEN-1")
    public = h.svc.public_manifest("GEN-1")
    trust = {"server_public_key": crypto.public_key_hex(h.settings.signing_key),
             "contributor_keys": h.settings.contributor_keys}


def write(name, value):
    (ROOT / "examples" / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


anchors = TrustAnchors(trust["server_public_key"], trust["contributor_keys"])
write("trust.json", trust)
write("proof_manifest.json", bundle["manifest"])
write("public_manifest_before_release.json", pre_release)
write("public_manifest_after_release.json", public)
write("audit_bundle_valid.json", bundle)
write("report_verified.json", verify_bundle(bundle, anchors))
tampered = json.loads(json.dumps(bundle))
order = tampered["manifest"]["question_order"]
order[0], order[1] = order[1], order[0]
write("audit_bundle_tampered.json", tampered)
write("report_failed.json", verify_bundle(tampered, anchors))
incomplete = {**bundle, "reveals": None}
write("audit_bundle_unreleased.json", incomplete)
write("report_incomplete.json", verify_bundle(incomplete, anchors))
print("examples written")
