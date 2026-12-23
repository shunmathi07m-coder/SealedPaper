"""Core types shared by all layers."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

OUTCOME_CONFIRMED = "Confirmed fingerprint match"
OUTCOME_PROBABLE = "Probable match"
OUTCOME_INCONCLUSIVE = "Inconclusive"
OUTCOME_NO_MATCH = "No matching fingerprint detected"
OUTCOME_INTEGRITY_FAILED = "Integrity verification failed"

RECORD_TYPES = (
    "paper_commitment", "question_bank_commitment", "blueprint_commitment",
    "fingerprint_assignment", "distribution_record", "security_event",
)

ATTRIBUTION_NOTICE = (
    "A fingerprint match is a technical association between a document and a registered "
    "copy. It does not prove who photographed, copied or leaked the paper."
)


class ForensicsError(Exception):
    status_code = 400


class ValidationError(ForensicsError):
    status_code = 422


class PermissionDenied(ForensicsError):
    status_code = 403


class NotFound(ForensicsError):
    status_code = 404


class Conflict(ForensicsError):
    status_code = 409


class IntegrityError(ForensicsError):
    status_code = 409


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: frozenset[str]


def require_investigator(p: Principal) -> None:
    if "investigator" not in p.roles:
        raise PermissionDenied("investigator role required")


def require_reader(p: Principal) -> None:
    if not p.roles & {"investigator", "auditor"}:
        raise PermissionDenied("investigator or auditor role required")


@dataclass(frozen=True)
class Detection:
    """One fingerprint detection reported by the Account 8 module."""
    fingerprint_id: str
    method: str
    quality: float                      # 0..1, as reported by the detector
    authenticated: bool | None = None   # True: payload cryptographically valid; False: invalid
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True)
class FingerprintResult:
    performed: bool
    detections: tuple[Detection, ...] = ()
    limitations: tuple[str, ...] = ()


@dataclass(frozen=True)
class Commitment:
    record_type: str       # one of RECORD_TYPES
    reference_id: str
    expected_sha256: str   # hash of the off-chain manifest/record


@dataclass(frozen=True)
class Assignment:
    """A registered fingerprint assignment."""
    fingerprint_id: str
    paper_id: str
    centre_id: str
    exam_id: str | None = None
    generation_id: str | None = None
    distributed_sha256: str | None = None
    page_text_sha256: tuple[str, ...] = ()
    page_sizes_pt: tuple[tuple[float, float], ...] = ()
    commitments: tuple[Commitment, ...] = ()
    distribution_consistent: bool | None = None  # None: no distribution data


@dataclass(frozen=True)
class ChainRecord:
    """An on-chain record as reported by the Account 9 module."""
    sha256: str
    tx_hash: str | None
    confirmations: int | None
    block_number: int | None = None


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def check_uuid(value: str) -> str:
    if not isinstance(value, str) or not _UUID.match(value):
        raise NotFound("unknown identifier")
    return value


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_hash(obj) -> str:
    return sha256_bytes(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode())


def normalise_hash(h: str) -> str:
    h = h.strip().lower()
    return h[2:] if h.startswith("0x") else h


def chain_entry(prev_hash: str, investigation_id: str, seq: int, action: str,
                actor: str, details: dict) -> dict:
    body = {"investigation_id": investigation_id, "seq": seq, "action": action,
            "actor_id": actor, "details": details, "timestamp": now_iso(),
            "prev_hash": prev_hash}
    return {**body, "entry_hash": canonical_hash(body)}


def verify_chain(entries: list[dict]) -> bool:
    prev = "0" * 64
    for seq, e in enumerate(entries, 1):
        body = {k: v for k, v in e.items() if k != "entry_hash"}
        if e["seq"] != seq or e["prev_hash"] != prev or canonical_hash(body) != e["entry_hash"]:
            return False
        prev = e["entry_hash"]
    return True
