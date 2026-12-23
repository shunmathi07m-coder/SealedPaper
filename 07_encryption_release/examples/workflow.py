"""Full release workflow against your PostgreSQL database (run `alembic upgrade head` first).

Uses settings from .env. Creates example records, waits for a short scheduled release,
and checks the decrypted bytes. The three identities stand in for authenticated users.
"""
import datetime as dt
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sealedpaper_secure import auth, crypto
from sealedpaper_secure.db import _factory
from sealedpaper_secure.config import get_settings
from sealedpaper_secure.errors import Forbidden
from sealedpaper_secure.keys import get_key_provider
from sealedpaper_secure.schemas import Decision, ReleaseConfig, SourceDocument
from sealedpaper_secure.service import SecureService, utcnow

settings = get_settings()


def person(name, centre=None):
    return auth.Principal(name, "example-role", "EXAMPLE", auth.ALL_PERMISSIONS, centre)


pdf = (ROOT / "samples" / "sample_input.pdf").read_bytes()
with _factory()() as session:
    service = SecureService(session, settings, get_key_provider(settings))
    meta = service.encrypt(person("controller"), SourceDocument(
        document_id=str(uuid.uuid4()), paper_id="PAPER-CS401-001", exam_id="EXAM-2026-CS-ODD",
        generation_id="GEN-20261223-001", document_hash=crypto.sha256(pdf)), pdf)
    eid = meta.encryption_id
    print("encrypted:", eid)
    release = utcnow() + dt.timedelta(seconds=5)
    version = service.configure(person("admin"), eid, ReleaseConfig(
        mode="scheduled", release_time=release, expiry_time=release + dt.timedelta(minutes=10),
        centre_ids=["CENTRE-12"])).policy_version
    service.request_approval(person("requester"), eid, version)
    for number in range(1, max(2, settings.min_approvals) + 1):
        state = service.decide(person(f"approver-{number}"), eid,
                               Decision(policy_version=version, approve=True))
    print("status:", state.status)
    officer = person("officer", "CENTRE-12")
    try:
        service.authorise(officer, eid)
        raise SystemExit("FAILED: premature access was allowed")
    except Forbidden as exc:
        print("before release time:", exc)
    time.sleep(6)
    grant = service.authorise(officer, eid)
    _, data = service.download(officer, grant.grant_id)
    print("downloaded and verified:", data == pdf)
