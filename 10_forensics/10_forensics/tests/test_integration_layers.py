"""FastAPI, SQLAlchemy and PyMuPDF layers. Skipped when a dependency is missing."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

from forensics.config import Settings
from forensics.domain import Principal
from forensics.repository import InMemoryRepository
from forensics.service import InvestigationService
from tests.doubles import SampleChain, SampleFingerprint

S = Path(__file__).resolve().parent.parent / "samples"
has = lambda *m: all(importlib.util.find_spec(x) for x in m)


def service(repo, root):
    return InvestigationService(Settings(storage_root=Path(root)), repo,
                                SampleFingerprint(S / "registry.json"),
                                SampleChain(S / "ledger.json"))


class Layers(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    @unittest.skipUnless(has("fastapi", "httpx", "multipart"), "FastAPI stack not installed")
    def test_api_flow(self):
        from fastapi.testclient import TestClient
        from forensics.api.app import create_app

        user = Principal("inv-1", frozenset({"investigator"}))
        client = TestClient(create_app(service(InMemoryRepository(), self.root), lambda: user))
        pdf = (S / "evidence" / "01_registered_copy.pdf").read_bytes()
        r = client.post("/forensics/investigations", files={"file": ("a.pdf", pdf)})
        self.assertEqual(r.status_code, 201)
        base = f"/forensics/investigations/{r.json()['investigation_id']}"
        self.assertEqual(client.post(base + "/analyse").status_code, 200)
        report = client.post(base + "/reports").json()
        download = client.get(f"/forensics/reports/{report['report_id']}")
        self.assertTrue(download.content.startswith(b"%PDF-"))

    @unittest.skipUnless(has("sqlalchemy"), "SQLAlchemy not installed")
    def test_sqlalchemy_repository(self):
        from forensics.db.models import Base
        from forensics.db.repository import SqlAlchemyRepository

        repo = SqlAlchemyRepository(f"sqlite:///{self.root}/t.db")
        Base.metadata.create_all(repo.engine)
        self.addCleanup(repo.engine.dispose)
        svc = service(repo, self.root)
        user = Principal("inv-1", frozenset({"investigator"}))
        with (S / "evidence" / "01_registered_copy.pdf").open("rb") as f:
            inv = svc.upload(user, "a.pdf", f)
        svc.analyse(user, inv["investigation_id"])
        svc.generate_report(user, inv["investigation_id"])
        self.assertTrue(svc.history(user, inv["investigation_id"])["chain_valid"])

    @unittest.skipUnless(has("pymupdf"), "PyMuPDF not installed")
    def test_pymupdf_backend(self):
        from forensics.pdf_backend import read_pdf

        info = read_pdf(S / "evidence" / "01_registered_copy.pdf", 10)
        self.assertEqual((info["backend"], info["page_count"]), ("PyMuPDF", 3))
