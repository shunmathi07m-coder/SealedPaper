"""Pure comparison and report logic (no I/O, standard library only)."""
from datetime import datetime, timezone

FIELDS = {
    "paper": ("exam_ref", "generation_ref", "question_bank_hash", "blueprint_hash",
              "manifest_hash", "generated_at"),
    "fingerprint": ("paper_ref", "fingerprint_hash", "centre_ref", "assigned_at", "status"),
    "distribution": ("paper_ref", "centre_ref", "event_hash", "distributed_at", "status"),
    "security_event": ("paper_ref", "data_hash", "occurred_at", "kind"),
}
IN_FLIGHT = {"SIGNED", "PENDING", "UNKNOWN"}


def compare(kind, ref, expected, confirmed, latest, tx_status=None):
    """expected: database values; confirmed/latest: chain values at a confirmed/head block."""
    mismatched = []
    if confirmed is None:
        if latest is not None or tx_status in IN_FLIGHT:
            result = "UNCONFIRMED"
        else:
            result = "MISSING_ON_CHAIN"
    elif expected is None:
        result = "MISSING_OFF_CHAIN"
    else:
        mismatched = [f for f in FIELDS[kind] if expected.get(f) != confirmed.get(f)]
        if not mismatched:
            result = "VERIFIED"
        elif latest is not None and all(expected.get(f) == latest.get(f) for f in FIELDS[kind]):
            result = "UNCONFIRMED"
        elif mismatched == ["status"] and tx_status in IN_FLIGHT:
            result = "UNCONFIRMED"
        else:
            result = "MISMATCH"
    return {"record_type": kind, "reference": ref, "result": result,
            "mismatched_fields": mismatched, "database": expected, "on_chain": confirmed}


def overall(findings):
    results = {f["result"] for f in findings}
    if results & {"MISMATCH", "MISSING_ON_CHAIN", "MISSING_OFF_CHAIN"}:
        return "FAIL"
    if not results or "UNCONFIRMED" in results:
        return "INCONCLUSIVE"
    return "PASS"


def build_report(paper_ref, findings, **metadata):
    counts = {}
    for f in findings:
        counts[f["result"]] = counts.get(f["result"], 0) + 1
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "paper_ref": paper_ref,
            **metadata, "overall_result": overall(findings), "summary": counts, "findings": findings}
