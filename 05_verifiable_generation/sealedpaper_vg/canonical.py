"""Deterministic serialisation: RFC 8785 (JSON Canonicalization Scheme), UTF-8.

Keys are sorted, there is no insignificant whitespace, numbers use the
ECMAScript form, NaN/Infinity and integers beyond 2**53-1 are rejected.
Strings are hashed exactly as stored: no Unicode normalisation is applied, so
visually identical but differently encoded text counts as a modification.
"""
import hashlib
from typing import Any

import rfc8785

from .errors import VGError


def canonical_bytes(value: Any) -> bytes:
    try:
        return rfc8785.dumps(value)
    except Exception as exc:
        raise VGError(f"value cannot be canonicalised: {exc}", "not_canonicalisable") from exc


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_json(value: Any) -> str:
    return sha256_hex(canonical_bytes(value))


def normalise_snapshot(snapshot: dict) -> dict:
    """Database row order is not stable, so questions are sorted by question_id."""
    questions = snapshot.get("questions")
    if not isinstance(questions, list) or not questions:
        raise VGError("question bank snapshot needs a non-empty 'questions' list")
    ids = [q.get("question_id") if isinstance(q, dict) else None for q in questions]
    if not all(isinstance(i, str) and i for i in ids):
        raise VGError("every question needs a non-empty string question_id")
    if len(set(ids)) != len(ids):
        raise VGError("duplicate question_id in snapshot", "duplicate_question_id")
    return {**snapshot, "questions": sorted(questions, key=lambda q: q["question_id"])}
