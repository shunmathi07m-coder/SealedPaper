"""Generate ILLUSTRATIVE reports from made-up inputs. No chain is contacted."""
import json

from blockchain_audit import audit
from blockchain_audit.commitments import Salter, manifest_hash
from blockchain_audit.config import ROOT

salt = Salter("illustrative-sample-pepper-not-secret")
ref = salt.ref("paper", "sample")
record = {"exam_ref": salt.ref("exam", "sample"), "generation_ref": salt.ref("generation", "sample"),
          "question_bank_hash": manifest_hash({"s": "bank"}), "blueprint_hash": manifest_hash({"s": "bp"}),
          "manifest_hash": manifest_hash({"s": "manifest"}), "generated_at": 1797984000}
tampered = record | {"manifest_hash": manifest_hash({"s": "altered"})}
for name, database, chain in (("pass", record, record), ("tampered", tampered, record),
                              ("missing", record, None)):
    report = audit.build_report(
        ref, [audit.compare("paper", ref, database, chain, chain, "CONFIRMED") | {"transactions": []}],
        SIMULATED=True, notice="Illustrative data only. Not from any blockchain.",
        network=None, contract_address=None, verified_at_block=None)
    (ROOT / "samples" / f"audit_report_{name}.json").write_text(json.dumps(report, indent=2) + "\n")
