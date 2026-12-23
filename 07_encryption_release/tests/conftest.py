import base64
import datetime as dt
import io
import os
import sys
from pathlib import Path

import pytest
from pypdf import PdfWriter
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from alembic import command
from alembic.config import Config

from sealedpaper_secure import auth, crypto
from sealedpaper_secure.config import Settings, get_settings
from sealedpaper_secure.keys import LocalKeyProvider
from sealedpaper_secure.schemas import Decision, ReleaseConfig, SourceDocument
from sealedpaper_secure.service import SecureService

URL = os.getenv("TEST_DATABASE_URL")
T0 = dt.datetime(2027, 1, 10, 8, 0, tzinfo=dt.timezone.utc)
HOUR = dt.timedelta(hours=1)


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now


@pytest.fixture(scope="session")
def engine():
    if not URL:
        pytest.exit("Set TEST_DATABASE_URL to a disposable PostgreSQL database", returncode=2)
    engine = create_engine(URL)
    with engine.begin() as c:  # wipes the disposable database
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    os.environ["SEALEDPAPER_DATABASE_URL"] = URL
    get_settings.cache_clear()
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")  # tests run the real migration
    yield engine
    engine.dispose()


@pytest.fixture
def settings(tmp_path):
    master = base64.b64encode(crypto.new_key()).decode()
    return Settings(encrypted_dir=tmp_path / "enc", master_keys=f"v1:{master}",
                    jwt_secret=base64.b64encode(crypto.new_key()).decode(), database_url=URL or "")


@pytest.fixture
def clock():
    return Clock()


def provider(settings):
    return LocalKeyProvider(settings.master_keys.get_secret_value(), settings.active_master_version,
                            settings.revoked_master_versions)


@pytest.fixture
def session(engine):
    with Session(engine, expire_on_commit=False) as s:
        yield s


@pytest.fixture
def institution():
    return "INST-" + base64.b32encode(os.urandom(10)).decode()


@pytest.fixture
def user(institution):
    def make(user_id="admin", centre="C1", permissions=auth.ALL_PERMISSIONS, inst=None):
        return auth.Principal(user_id, "role-1", inst or institution, frozenset(permissions), centre)
    return make


@pytest.fixture
def service(session, settings, clock):
    return SecureService(session, settings, provider(settings), clock)


@pytest.fixture(scope="session")
def pdf():
    writer, buffer = PdfWriter(), io.BytesIO()
    writer.add_blank_page(595, 842)
    writer.add_metadata({"/Title": "Test examination paper"})
    writer.write(buffer)
    return buffer.getvalue()


def source(pdf, document_id="doc-1"):
    return SourceDocument(document_id=document_id, paper_id="PAPER-1", exam_id="EXAM-1",
                          generation_id="GEN-1", document_hash=crypto.sha256(pdf))


def config(**kw):
    base = dict(mode="scheduled", release_time=T0 + HOUR, expiry_time=T0 + 4 * HOUR,
                centre_ids=["C1", "C2"], required_approvals=2)
    return ReleaseConfig(**(base | kw))


@pytest.fixture
def encrypted(service, user, pdf):
    return service.encrypt(user("encryptor"), source(pdf), pdf)


@pytest.fixture
def approved(service, user, encrypted):
    """Configure, request and approve with two distinct approvers."""
    def run(**kw):
        eid = encrypted.encryption_id
        version = service.configure(user(), eid, config(**kw)).policy_version
        service.request_approval(user("requester"), eid, version)
        for name in ("approver-1", "approver-2"):
            result = service.decide(user(name), eid, Decision(policy_version=version, approve=True))
        assert result.status in ("approved", "released")
        return eid
    return run
