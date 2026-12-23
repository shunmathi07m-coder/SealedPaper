"""Persistence interface and an in-memory implementation (tests and demos only)."""
from __future__ import annotations

import copy
import threading

from .domain import chain_entry


class InMemoryRepository:
    def __init__(self):
        self._lock = threading.RLock()
        self.investigations: dict = {}
        self.analyses: list = []
        self.reports: dict = {}
        self.activity: dict = {}

    def add_investigation(self, inv: dict) -> None:
        with self._lock:
            self.investigations[inv["investigation_id"]] = copy.deepcopy(inv)

    def get_investigation(self, investigation_id: str) -> dict | None:
        return copy.deepcopy(self.investigations.get(investigation_id))

    def list_investigations(self, limit: int, offset: int) -> list[dict]:
        rows = sorted(self.investigations.values(), key=lambda r: r["created_at"], reverse=True)
        return copy.deepcopy(rows[offset:offset + limit])

    def claim_for_analysis(self, investigation_id: str) -> bool:
        with self._lock:
            inv = self.investigations[investigation_id]
            if inv["analysis_status"] == "ANALYZING":
                return False
            inv["analysis_status"] = "ANALYZING"
            return True

    def update_investigation(self, investigation_id: str, **fields) -> None:
        with self._lock:
            self.investigations[investigation_id].update(fields)

    def add_analysis(self, analysis: dict) -> None:
        self.analyses.append(copy.deepcopy(analysis))

    def latest_analysis(self, investigation_id: str) -> dict | None:
        rows = [a for a in self.analyses if a["investigation_id"] == investigation_id]
        return copy.deepcopy(rows[-1]) if rows else None

    def add_report(self, report: dict) -> None:
        self.reports[report["report_id"]] = dict(report)

    def get_report(self, report_id: str) -> dict | None:
        return copy.deepcopy(self.reports.get(report_id))

    def add_activity(self, investigation_id: str, action: str, actor: str, details: dict) -> None:
        with self._lock:
            log = self.activity.setdefault(investigation_id, [])
            prev = log[-1]["entry_hash"] if log else "0" * 64
            log.append(chain_entry(prev, investigation_id, len(log) + 1, action, actor,
                                   copy.deepcopy(details)))

    def list_activity(self, investigation_id: str) -> list[dict]:
        return copy.deepcopy(self.activity.get(investigation_id, []))
