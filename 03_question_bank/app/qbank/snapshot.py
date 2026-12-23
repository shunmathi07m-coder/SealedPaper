"""Deterministic snapshot of a bank version, for the external commitment module.

The same (bank, version) always yields byte-identical output. No hashing here.
"""
import json
import unicodedata
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from app.qbank.errors import not_found
from app.qbank.models import BankVersion, QuestionVersion

SCHEMA = "sealedpaper.question-bank-snapshot/1"


def canonical(value: Any) -> Any:
    """Recursively apply Unicode NFC so equivalent text has one byte form."""
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, list):
        return [canonical(v) for v in value]
    if isinstance(value, dict):
        return {canonical(k): canonical(v) for k, v in value.items()}
    return value


def build_snapshot(db: Session, bank_id: int, version: int) -> bytes:
    record = db.get(BankVersion, (bank_id, version))
    if record is None:
        raise not_found("Bank version")
    questions = []
    if record.manifest:
        pairs = [tuple(p) for p in record.manifest]
        rows = db.scalars(
            select(QuestionVersion)
            .where(tuple_(QuestionVersion.question_id, QuestionVersion.version).in_(pairs))
            .order_by(QuestionVersion.question_id))
        questions = [r.data for r in rows]
    document = {
        "schema": SCHEMA,
        "bank": {**record.bank_data, "version": record.version},
        "question_count": len(questions),
        "questions": questions,
    }
    return json.dumps(canonical(document), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")
