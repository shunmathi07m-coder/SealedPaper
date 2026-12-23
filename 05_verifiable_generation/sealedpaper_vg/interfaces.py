"""Ports the host SealedPaper backend implements. The module reads host data only
through these; it never creates or alters host tables."""
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class GenerationRecord:
    generation_id: str
    exam_id: str
    paper_id: str
    question_order: list[str]


@dataclass(frozen=True)
class Principal:
    user_id: str
    permissions: frozenset[str]
    exam_ids: frozenset[str] | None = None  # None = not restricted by exam

    def can_access_exam(self, exam_id: str) -> bool:
        return self.exam_ids is None or exam_id in self.exam_ids


class HostRepository(Protocol):
    def get_approved_snapshot(self, question_bank_id: str, version: str) -> dict | None:
        """{"question_bank_id","version","questions":[{"question_id",...}]} for APPROVED banks only."""

    def get_blueprint(self, blueprint_id: str, version: str) -> dict | None:
        """{"blueprint_id","version","exam_id","sections":[...]}"""

    def get_generation(self, generation_id: str) -> GenerationRecord | None:
        """The paper actually produced and stored by the generation engine."""


class InMemoryRepository:
    """For tests, examples and local development only."""

    def __init__(self):
        self.snapshots: dict[tuple[str, str], dict] = {}
        self.blueprints: dict[tuple[str, str], dict] = {}
        self.generations: dict[str, GenerationRecord] = {}

    def get_approved_snapshot(self, question_bank_id, version):
        return self.snapshots.get((question_bank_id, version))

    def get_blueprint(self, blueprint_id, version):
        return self.blueprints.get((blueprint_id, version))

    def get_generation(self, generation_id):
        return self.generations.get(generation_id)
