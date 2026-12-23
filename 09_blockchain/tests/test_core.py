"""Standard-library tests: no chain, database or third-party package needed."""
import unittest

from blockchain_audit import audit
from blockchain_audit.commitments import Salter, bytes32, manifest_hash

PAPER = {f: "0x" + "1" * 64 for f in audit.FIELDS["paper"]} | {"generated_at": 100}


class CoreTests(unittest.TestCase):
    def test_manifest_hash_is_order_independent_and_detects_change(self):
        self.assertEqual(manifest_hash({"a": 1, "b": 2}), manifest_hash({"b": 2, "a": 1}))
        self.assertNotEqual(manifest_hash({"a": 1}), manifest_hash({"a": 2}))

    def test_references_are_salted_and_domain_separated(self):
        a, b = Salter("a" * 32), Salter("b" * 32)
        self.assertNotEqual(a.ref("centre", 1), b.ref("centre", 1))
        self.assertNotEqual(a.ref("centre", 1), a.ref("paper", 1))
        with self.assertRaises(ValueError):
            Salter("short")

    def test_invalid_digests_rejected(self):
        for bad in ("", "0x12", "zz" * 32, "0" * 64):
            with self.assertRaises(ValueError):
                bytes32(bad)

    def result(self, expected, confirmed, latest, status=None):
        return audit.compare("paper", "r", expected, confirmed, latest, status)["result"]

    def test_comparison_outcomes(self):
        changed = PAPER | {"manifest_hash": "0x" + "2" * 64}
        self.assertEqual(self.result(PAPER, PAPER, PAPER), "VERIFIED")
        self.assertEqual(self.result(changed, PAPER, PAPER), "MISMATCH")
        self.assertEqual(self.result(PAPER, None, None, "CONFIRMED"), "MISSING_ON_CHAIN")
        self.assertEqual(self.result(PAPER, None, PAPER), "UNCONFIRMED")
        self.assertEqual(self.result(PAPER, None, None, "PENDING"), "UNCONFIRMED")
        self.assertEqual(self.result(None, PAPER, PAPER), "MISSING_OFF_CHAIN")
        self.assertEqual(self.result(changed, PAPER, PAPER, "PENDING"), "MISMATCH")

    def test_overall_result(self):
        self.assertEqual(audit.overall([]), "INCONCLUSIVE")
        self.assertEqual(audit.overall([{"result": "VERIFIED"}]), "PASS")
        self.assertEqual(audit.overall([{"result": "UNCONFIRMED"}, {"result": "MISMATCH"}]), "FAIL")


if __name__ == "__main__":
    unittest.main()
