"""Interfaces to the existing Account 8 (fingerprint) and Account 9 (blockchain) modules.

Nothing here detects fingerprints or stores blockchain data. Point the *_FACTORY
settings at small adapters around the real modules.
"""
from __future__ import annotations

import importlib
from pathlib import Path
from typing import Protocol

from .domain import Assignment, ChainRecord, FingerprintResult


class FingerprintVerifier(Protocol):
    def verify(self, file_path: Path, media_type: str) -> FingerprintResult: ...
    def find_assignments(self, fingerprint_id: str) -> list[Assignment]: ...


class BlockchainVerifier(Protocol):
    def get_record(self, record_type: str, reference_id: str) -> ChainRecord | None: ...


class NotConfiguredFingerprint:
    def verify(self, file_path, media_type):
        return FingerprintResult(False, limitations=("fingerprint module is not configured",))

    def find_assignments(self, fingerprint_id):
        return []


def load(spec: str):
    module, _, attr = spec.partition(":")
    if not module or not attr:
        raise ValueError(f"expected 'module:callable', got {spec!r}")
    return getattr(importlib.import_module(module), attr)
