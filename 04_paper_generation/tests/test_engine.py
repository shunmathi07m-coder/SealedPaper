"""Engine tests: no database needed."""
from collections import Counter
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.papergen import engine
from app.papergen.schemas import BlueprintConfig
from app.papergen.seeds import SeededRandom


def config(**changes):
    body = {"exam_id": 1, "question_bank_id": 1, "name": "n", "subject": "s",
            "duration_minutes": 60, "total_marks": "4", "total_questions": 4,
            "sections": [{"name": "A", "question_count": 2, "marks_per_question": "1"},
                         {"name": "B", "question_count": 2, "marks_per_question": "1",
                          "question_types": ["mcq"]}]}
    return BlueprintConfig.model_validate({**body, **changes})


def candidate(i, difficulty="easy", topic="a", kind="mcq", marks="1"):
    return engine.Candidate(i, 1, difficulty, topic, kind, Decimal(marks), ("A", "B", "C", "D"))


def run(cfg, pool, seed=b"s" * 32):
    return engine.select(cfg, pool, SeededRandom(seed, "test"), True)


def test_overlapping_constraints_are_solved_exactly():
    # Only one split works: the two short answers must both go to section A.
    pool = [candidate(1, "easy", "a", "short_answer"), candidate(2, "hard", "b", "short_answer"),
            candidate(3, "easy", "b"), candidate(4, "hard", "a"),
            *(candidate(i, "hard", "b") for i in range(5, 30))]
    cfg = config(difficulty_distribution={"easy": 50, "hard": 50},
                 topic_distribution={"a": 50, "b": 50},
                 question_type_distribution={"mcq": 50, "short_answer": 50})
    for n in range(20):
        result = run(cfg, pool, bytes([n]) * 32)
        chosen = [s.candidate for s in result]
        assert Counter(c.difficulty for c in chosen) == {"easy": 2, "hard": 2}
        assert Counter(c.topic for c in chosen) == {"a": 2, "b": 2}
        assert {s.candidate.question_id for s in result if s.section_index == 0} == {1, 2}
        assert len({c.question_id for c in chosen}) == 4


def test_impossible_combination_is_reported():
    # Each target is individually available, but section B needs 2 MCQs and only 1 is allowed.
    pool = [candidate(i) for i in range(4)]
    pool += [candidate(i, kind="short_answer") for i in range(4, 8)]
    cfg = config(question_type_distribution={"mcq": 25, "short_answer": 75})
    with pytest.raises(engine.Unsatisfiable, match="same time"):
        engine.check_feasible(cfg, pool)


def test_same_seed_reproduces_and_pool_order_does_not_matter():
    pool = [candidate(i) for i in range(40)]
    first = run(config(), pool)
    assert run(config(), list(reversed(pool))) == first
    assert run(config(), pool, b"t" * 32) != first
    assert any(s.option_order != ("A", "B", "C", "D") for s in first)


@pytest.mark.parametrize("changes", [
    {"total_marks": "5"},
    {"total_questions": 5},
    {"difficulty_distribution": {"easy": 50, "hard": 40}},
    {"difficulty_distribution": {"easy": 33, "hard": 67}},
])
def test_invalid_blueprints(changes):
    with pytest.raises(ValidationError):
        config(**changes)
