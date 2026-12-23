"""Generation seed interface and the reference selection algorithm.

ASSUMPTION: Account 4's interface specification was not available when this was
written. `GenerationSeed` and `PaperEngine` define the contract this module
offers. See docs/INTEGRATION.md for how to adapt Account 4's engine.
"""
import hashlib
import hmac
from dataclasses import dataclass, field
from typing import Protocol

from .canonical import canonical_bytes
from .errors import VGError


@dataclass(frozen=True)
class GenerationSeed:
    seed_id: str
    generation_id: str
    seed: bytes = field(repr=False)  # never printed or logged via repr
    derivation: str = "HKDF-SHA256"


class PaperEngine(Protocol):
    algorithm_version: str

    def generate(self, snapshot: dict, blueprint: dict, seed: GenerationSeed) -> list[str]:
        """Return question IDs in paper order. MUST be a pure, deterministic function."""

    def conforms(self, snapshot: dict, blueprint: dict, order: list[str]) -> str | None:
        """Seed-independent blueprint check. Return None, or why the paper does not conform."""


def _matches(question: dict, filters: dict) -> bool:
    return all(key in question and question[key] == value for key, value in filters.items())


def _sections(blueprint: dict) -> list[dict]:
    sections = blueprint.get("sections")
    if not isinstance(sections, list) or not sections:
        raise VGError("blueprint needs a non-empty 'sections' list", "invalid_blueprint")
    seen = set()
    for s in sections:
        if (not isinstance(s, dict) or not isinstance(s.get("section_id"), str)
                or type(s.get("count")) is not int or s["count"] < 1
                or not isinstance(s.get("filters", {}), dict) or s["section_id"] in seen):
            raise VGError("each section needs a unique section_id, integer count >= 1 and "
                          "optional filters object", "invalid_blueprint")
        seen.add(s["section_id"])
    return sections


class ReferenceEngine:
    """Ranks candidates by HMAC-SHA256(seed, label): no modulo bias, no `random` module.

    Sections are filled greedily in blueprint order, so overlapping filters can
    leave a later section short; this fails loudly rather than relaxing rules.
    """
    algorithm_version = "sp-hmac-select-1"

    @staticmethod
    def _rank(seed: bytes, purpose: str, section_id: str, qid: str) -> bytes:
        return hmac.new(seed, canonical_bytes([purpose, section_id, qid]), hashlib.sha256).digest()

    def generate(self, snapshot: dict, blueprint: dict, seed: GenerationSeed) -> list[str]:
        order: list[str] = []
        used: set[str] = set()
        for section in _sections(blueprint):
            sid = section["section_id"]
            eligible = [q["question_id"] for q in snapshot["questions"]
                        if q["question_id"] not in used and _matches(q, section.get("filters", {}))]
            if len(eligible) < section["count"]:
                raise VGError(f"section {sid} needs {section['count']} questions, "
                              f"only {len(eligible)} eligible", "blueprint_unsatisfiable")
            chosen = sorted(eligible, key=lambda q: self._rank(seed.seed, "select", sid, q))
            chosen = chosen[:section["count"]]
            used.update(chosen)
            order += sorted(chosen, key=lambda q: self._rank(seed.seed, "order", sid, q))
        return order

    def conforms(self, snapshot: dict, blueprint: dict, order: list[str]) -> str | None:
        by_id = {q["question_id"]: q for q in snapshot["questions"]}
        sections = _sections(blueprint)
        expected = sum(s["count"] for s in sections)
        if len(order) != expected:
            return f"paper has {len(order)} questions, blueprint requires {expected}"
        if len(set(order)) != len(order):
            return "paper repeats a question"
        start = 0
        for s in sections:
            for qid in order[start:start + s["count"]]:
                if qid not in by_id or not _matches(by_id[qid], s.get("filters", {})):
                    return f"question {qid} does not satisfy section {s['section_id']}"
            start += s["count"]
        return None


DEFAULT_ENGINES: dict[str, PaperEngine] = {ReferenceEngine.algorithm_version: ReferenceEngine()}
