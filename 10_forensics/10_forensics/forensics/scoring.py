"""Rule-based evidence score (0-100). It is NOT a probability. See docs/SCORING.md."""
from __future__ import annotations

from .domain import (OUTCOME_CONFIRMED, OUTCOME_INCONCLUSIVE, OUTCOME_INTEGRITY_FAILED,
                     OUTCOME_NO_MATCH, OUTCOME_PROBABLE)

WEIGHTS = {"detection_quality": 30, "registered_match": 25, "document_integrity": 10,
           "blockchain": 15, "distribution": 10, "completeness": 10}
MIN_PROBABLE_QUALITY = 0.60
MIN_CONFIRMED_QUALITY = 0.90


def assess(*, fingerprint_performed: bool, detections: list, matches: list,
           checks: list, blockchain: list, distribution_consistent) -> dict:
    """matches: list of (Detection, Assignment) pairs found in the registry."""
    reasons: list[str] = []
    best = max((d.quality for d, _ in matches), default=0.0)
    best = max(0.0, min(1.0, best))
    targets = {(a.paper_id, a.centre_id, a.fingerprint_id) for _, a in matches}
    unique = len(targets) == 1
    statuses = [r["status"] for r in blockchain]

    performed = [c for c in checks if c["performed"]]
    observed = {c["flag"] for c in checks if c["flag"] and c["strength"] == "observed"}
    components = {
        "detection_quality": WEIGHTS["detection_quality"] * best,
        "registered_match": WEIGHTS["registered_match"] if unique else 0,
        "document_integrity": 0 if not performed else
            WEIGHTS["document_integrity"] * (0.5 if observed else 1),
        "blockchain": WEIGHTS["blockchain"] * statuses.count("VERIFIED") / len(statuses)
            if statuses else 0,
        "distribution": WEIGHTS["distribution"] if distribution_consistent is True else 0,
        "completeness": WEIGHTS["completeness"] * len(performed) / len(checks) if checks else 0,
    }
    score = sum(components.values())

    assignment_ok = any(r["record_type"] == "fingerprint_assignment" and r["status"] == "VERIFIED"
                        for r in blockchain)
    if any(d.authenticated is False for d in detections):
        outcome = OUTCOME_INTEGRITY_FAILED
        reasons.append("A detected fingerprint payload failed authentication.")
    elif "MISMATCH" in statuses:
        outcome = OUTCOME_INTEGRITY_FAILED
        reasons.append("A registered record does not match its blockchain commitment.")
    elif not fingerprint_performed:
        outcome = OUTCOME_INCONCLUSIVE
        reasons.append("Fingerprint verification could not be performed.")
    elif not matches:
        outcome = OUTCOME_NO_MATCH
        reasons.append("A fingerprint was detected but is not registered." if detections else
                       "No fingerprint was detected. This does not show the document is unrelated.")
    elif not unique:
        outcome = OUTCOME_INCONCLUSIVE
        reasons.append("Detections point to more than one registered assignment.")
    elif best < MIN_PROBABLE_QUALITY:
        outcome = OUTCOME_INCONCLUSIVE
        reasons.append("Detection quality is too low to support attribution.")
    elif distribution_consistent is False:
        outcome = OUTCOME_INCONCLUSIVE
        reasons.append("Distribution records are inconsistent with the assignment.")
    elif (best >= MIN_CONFIRMED_QUALITY and assignment_ok and distribution_consistent is True
          and any(d.authenticated is True and d.quality >= MIN_CONFIRMED_QUALITY
                  for d, _ in matches)):
        outcome = OUTCOME_CONFIRMED
        reasons.append("Authenticated high-quality detection with a verified assignment "
                       "record and consistent distribution record.")
    else:
        outcome = OUTCOME_PROBABLE
        reasons.append("A single registered assignment matches, but at least one condition "
                       "for confirmation is not met.")

    if outcome not in (OUTCOME_CONFIRMED, OUTCOME_PROBABLE):
        score = min(score, 30)
    return {"outcome": outcome, "score": round(score, 1), "reasons": reasons,
            "components": {k: round(v, 1) for k, v in components.items()},
            "calibrated": False}
