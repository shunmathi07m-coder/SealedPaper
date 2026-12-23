import io
import shutil
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from pypdf import PdfReader

from forensics.config import Settings
from forensics.domain import *  # noqa: F403
from forensics.repository import InMemoryRepository
from forensics.service import InvestigationService
from tests.doubles import SampleChain, SampleFingerprint

S = Path(__file__).resolve().parent.parent / "samples"
INV = Principal("inv-1", frozenset({"investigator"}))
AUD = Principal("aud-1", frozenset({"auditor"}))
NOBODY = Principal("x", frozenset({"teacher"}))


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.repo = InMemoryRepository()
        self.chain = SampleChain(S / "ledger.json")
        self.fp = SampleFingerprint(S / "registry.json")
        self.svc = InvestigationService(Settings(storage_root=Path(self.dir)), self.repo,
                                        self.fp, self.chain)

    def upload(self, name, data=None, filename=None):
        data = data if data is not None else (S / "evidence" / name).read_bytes()
        return self.svc.upload(INV, filename or name, io.BytesIO(data))

    def run_sample(self, name):
        inv = self.upload(name)
        result = self.svc.analyse(INV, inv["investigation_id"])
        return self.repo.get_investigation(inv["investigation_id"]), result


class UploadTests(Base):
    def test_pdf_and_image_upload_hash_and_preservation(self):
        for name in ("01_registered_copy.pdf", "03_photographed_page.jpg"):
            data = (S / "evidence" / name).read_bytes()
            inv = self.upload(name)
            self.assertEqual(inv["uploaded_file_hash"], sha256_bytes(data))
            stored = Path(self.dir) / "evidence" / inv["evidence_id"] / "original.bin"
            self.svc.analyse(INV, inv["investigation_id"])
            self.assertEqual(stored.read_bytes(), data)
            self.assertEqual(stored.stat().st_mode & 0o222, 0)

    def test_rejects_invalid_files(self):
        for name, data in (("a.exe", b"MZ"), ("a.pdf", b"not a pdf"), ("a.png", b""),
                           ("a.jpg", b"\xff\xd8\xffgarbage")):
            with self.assertRaises(ValidationError, msg=name):
                self.upload(name, data)
        self.assertEqual(list((Path(self.dir) / "tmp").iterdir()), [])
        self.assertEqual(list((Path(self.dir) / "evidence").iterdir()), [])

    def test_size_limit(self):
        self.svc.store.settings = Settings(storage_root=Path(self.dir), max_upload_bytes=100)
        with self.assertRaises(ValidationError):
            self.upload("01_registered_copy.pdf")

    def test_path_traversal(self):
        inv = self.upload("01_registered_copy.pdf", filename="../../etc/passwd.pdf")
        self.assertEqual(inv["original_filename"], "passwd.pdf")
        with self.assertRaises(NotFound):
            self.svc.status(INV, "../../etc")
        with self.assertRaises(NotFound):
            self.svc.download_report(INV, "../../etc/passwd")


class OutcomeTests(Base):
    def test_confirmed(self):
        inv, result = self.run_sample("01_registered_copy.pdf")
        self.assertEqual(result["assessment"]["outcome"], OUTCOME_CONFIRMED)
        self.assertEqual(inv["centre_id"], "CENTRE-017")
        self.assertEqual({b["status"] for b in result["blockchain"]}, {"VERIFIED"})

    def test_modified_document(self):
        _, result = self.run_sample("02_pages_extracted_reordered.pdf")
        flags = {c["flag"] for c in result["checks"]}
        self.assertTrue({"page_extraction", "page_reordering", "not_byte_identical"} <= flags)

    def test_photograph_is_only_probable(self):
        _, result = self.run_sample("03_photographed_page.jpg")
        self.assertEqual(result["assessment"]["outcome"], OUTCOME_PROBABLE)

    def test_unknown_fingerprint(self):
        inv, result = self.run_sample("04_no_fingerprint.pdf")
        self.assertEqual(result["assessment"]["outcome"], OUTCOME_NO_MATCH)
        self.assertIsNone(inv["centre_id"])
        self.assertLessEqual(result["assessment"]["score"], 30)
        self.fp.rows = []
        _, result = self.run_sample("01_registered_copy.pdf")
        self.assertEqual(result["assessment"]["outcome"], OUTCOME_NO_MATCH)

    def test_no_fingerprint_module_is_inconclusive(self):
        self.svc = InvestigationService(self.svc.settings, self.repo)
        inv, result = self.run_sample("01_registered_copy.pdf")
        self.assertEqual(result["assessment"]["outcome"], OUTCOME_INCONCLUSIVE)
        self.assertIsNone(inv["centre_id"])

    def test_ambiguous_is_inconclusive(self):
        self.fp.rows.append(replace(self.fp.rows[0], centre_id="CENTRE-099"))
        inv, result = self.run_sample("01_registered_copy.pdf")
        self.assertEqual(result["assessment"]["outcome"], OUTCOME_INCONCLUSIVE)
        self.assertIsNone(inv["centre_id"])

    def test_blockchain_missing_unconfirmed_mismatch(self):
        key = "fingerprint_assignment:FP-SAMPLE-C017"
        original = dict(self.chain.records[key])
        for change, status, outcome in (
                (None, "MISSING", OUTCOME_PROBABLE),
                ({"confirmations": 1}, "UNCONFIRMED", OUTCOME_PROBABLE),
                ({"sha256": "0" * 64}, "MISMATCH", OUTCOME_INTEGRITY_FAILED)):
            if change is None:
                del self.chain.records[key]
            else:
                self.chain.records[key] = {**original, **change}
            _, result = self.run_sample("01_registered_copy.pdf")
            row = next(b for b in result["blockchain"]
                       if b["record_type"] == "fingerprint_assignment")
            self.assertEqual((row["status"], result["assessment"]["outcome"]), (status, outcome))

    def test_rpc_checker_can_refute_confirmation(self):
        self.svc.tx_checker = lambda tx: None
        _, result = self.run_sample("01_registered_copy.pdf")
        self.assertEqual({b["status"] for b in result["blockchain"]}, {"UNCONFIRMED"})

    def test_evidence_tampering_is_detected(self):
        inv = self.upload("01_registered_copy.pdf")
        stored = Path(self.dir) / "evidence" / inv["evidence_id"] / "original.bin"
        stored.chmod(0o600)
        stored.write_bytes(b"%PDF-changed")
        with self.assertRaises(IntegrityError):
            self.svc.analyse(INV, inv["investigation_id"])
        row = self.repo.get_investigation(inv["investigation_id"])
        self.assertEqual((row["analysis_status"], row["outcome"]),
                         ("FAILED", OUTCOME_INTEGRITY_FAILED))


class AuditAndReportTests(Base):
    def test_history_report_and_download(self):
        inv, _ = self.run_sample("01_registered_copy.pdf")
        iid = inv["investigation_id"]
        self.svc.review(INV, iid, "Checked against centre register.")
        rec = self.svc.generate_report(INV, iid)
        data, _ = self.svc.download_report(AUD, rec["report_id"])
        text = "".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)
        for expected in (iid, inv["uploaded_file_hash"], OUTCOME_CONFIRMED, "0x", "CENTRE-017"):
            self.assertIn(expected, text)
        self.assertNotIn("add 1 and 2", text)
        history = self.svc.history(AUD, iid)
        self.assertTrue(history["chain_valid"])
        actions = {e["action"] for e in history["entries"]}
        self.assertTrue({"EVIDENCE_UPLOADED", "FILE_HASHED", "ANALYSIS_STARTED",
                         "FINGERPRINT_CHECKED", "BLOCKCHAIN_VERIFIED", "INVESTIGATOR_REVIEW",
                         "REPORT_GENERATED", "REPORT_DOWNLOADED"} <= actions)
        self.repo.activity[iid][1]["actor_id"] = "someone-else"
        self.assertFalse(self.svc.history(AUD, iid)["chain_valid"])

    def test_permissions(self):
        inv, _ = self.run_sample("01_registered_copy.pdf")
        iid = inv["investigation_id"]
        self.svc.findings(AUD, iid)
        for call in (lambda: self.svc.upload(AUD, "a.pdf", io.BytesIO(b"%PDF-")),
                     lambda: self.svc.analyse(AUD, iid),
                     lambda: self.svc.review(AUD, iid, "n"),
                     lambda: self.svc.generate_report(AUD, iid),
                     lambda: self.svc.recheck_blockchain(AUD, iid),
                     lambda: self.svc.status(NOBODY, iid),
                     lambda: self.svc.list_investigations(NOBODY)):
            with self.assertRaises(PermissionDenied):
                call()


if __name__ == "__main__":
    unittest.main()
