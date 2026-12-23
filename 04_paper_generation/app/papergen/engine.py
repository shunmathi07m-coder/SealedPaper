"""Pure selection engine: no database, no clock, no global randomness.

Questions are visited in a random order. Each is placed in a section only if the
remaining requirements can still be met exactly, which an exhaustive (memoised)
search over question categories decides. So a paper is produced whenever one
exists, and it is never partial.
"""
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal

from app.papergen.schemas import BlueprintConfig
from app.papergen.seeds import SeededRandom

ALGORITHM_VERSION = "sp-select-1"
DIMENSIONS = ("difficulty", "topic", "question_type")
NODE_LIMIT = 300_000


@dataclass(frozen=True)
class Candidate:
    question_id: int
    version: int
    difficulty: str
    topic: str
    question_type: str
    marks: Decimal
    option_keys: tuple[str, ...]


@dataclass(frozen=True)
class Selected:
    candidate: Candidate
    section_index: int
    option_order: tuple[str, ...]


class Unsatisfiable(Exception):
    def __init__(self, message: str, shortages: list[dict] | None = None):
        super().__init__(message)
        self.shortages = shortages or []


class TooComplex(Exception):
    pass


class _Solver:
    def __init__(self, config: BlueprintConfig):
        targets = config.targets()
        self.active = [i for i, d in enumerate(DIMENSIONS) if targets[d] is not None]
        self.sections = config.sections
        self.labels = [("section", s) for s in range(len(config.sections))]
        need = [s.question_count for s in config.sections]
        self.index: dict[tuple[int, str], int] = {}
        for d in self.active:
            for value, count in sorted(targets[DIMENSIONS[d]].items()):
                self.index[(d, value)] = len(need)
                need.append(count)
        self.need = tuple(need)

    def cell(self, c: Candidate) -> tuple | None:
        """(marks, type, constraint slots) or None if no section can take it."""
        attributes = (c.difficulty, c.topic.casefold(), c.question_type)
        slots = []
        for d in self.active:
            slot = self.index.get((d, attributes[d]))
            if slot is None:
                return None
            slots.append(slot)
        key = (c.marks, c.question_type, tuple(slots))
        return key if self.sections_for(key) else None

    def sections_for(self, key: tuple) -> list[int]:
        marks, kind, _ = key
        return [i for i, s in enumerate(self.sections)
                if s.marks_per_question == marks
                and (not s.question_types or kind in s.question_types)]

    def feasible(self, available: Counter, need: tuple[int, ...]) -> bool:
        cells = sorted((k for k, n in available.items() if n > 0),
                       key=lambda k: (len(self.sections_for(k)), str(k)))
        options = [self.sections_for(k) for k in cells]
        # capacity[i][slot]: most that cells i.. could still contribute to a slot
        capacity = [[0] * len(need)]
        for key, sections in zip(reversed(cells), reversed(options)):
            row = capacity[-1].copy()
            for slot in [*sections, *key[2]]:
                row[slot] += available[key]
            capacity.append(row)
        capacity.reverse()
        failed: set = set()
        nodes = 0

        def search(i: int, left: tuple[int, ...]) -> bool:
            nonlocal nodes
            if not any(left):
                return True
            if i == len(cells) or (i, left) in failed:
                return False
            if any(n > capacity[i][slot] for slot, n in enumerate(left)):
                return False
            slots = cells[i][2]
            limit = min([available[cells[i]], *(left[s] for s in slots)])

            def place(j: int, used: int, state: tuple[int, ...]) -> bool:
                nonlocal nodes
                nodes += 1
                if nodes > NODE_LIMIT:
                    raise TooComplex
                if j == len(options[i]):
                    return search(i + 1, state)
                section = options[i][j]
                for take in range(min(limit - used, state[section]), -1, -1):
                    updated = list(state)
                    updated[section] -= take
                    for s in slots:
                        updated[s] -= take
                    if place(j + 1, used + take, tuple(updated)):
                        return True
                return False

            if place(0, 0, left):
                return True
            failed.add((i, left))
            return False

        return search(0, need)


def _shortages(solver: _Solver, config: BlueprintConfig, cells: list[tuple]) -> list[dict]:
    """Name each single requirement the bank cannot meet on its own."""
    found = []
    for i, section in enumerate(config.sections):
        have = sum(i in solver.sections_for(k) for k in cells)
        if have < section.question_count:
            found.append({"constraint": "section", "value": section.name,
                          "required": section.question_count, "available": have})
    for (d, value), slot in solver.index.items():
        have = sum(slot in k[2] for k in cells)
        if have < solver.need[slot]:
            found.append({"constraint": DIMENSIONS[d], "value": value,
                          "required": solver.need[slot], "available": have})
    return found


def check_feasible(config: BlueprintConfig, pool: list[Candidate]) -> None:
    solver = _Solver(config)
    cells = [k for k in map(solver.cell, pool) if k]
    shortages = _shortages(solver, config, cells)
    if shortages:
        raise Unsatisfiable("Not enough eligible questions", shortages)
    if not solver.feasible(Counter(cells), solver.need):
        raise Unsatisfiable("Each requirement has enough questions, but they cannot all be "
                            "met at the same time")


def select(config: BlueprintConfig, pool: list[Candidate], rng: SeededRandom,
           shuffle_options: bool) -> list[Selected]:
    """Return questions in final paper order (section by section)."""
    check_feasible(config, pool)
    solver = _Solver(config)
    order = sorted(pool, key=lambda c: c.question_id)
    rng.shuffle(order)
    entries = [(c, key) for c in order if (key := solver.cell(c))]
    available = Counter(key for _, key in entries)
    need = solver.need
    chosen: list[list[Candidate]] = [[] for _ in config.sections]
    used: set[int] = set()
    dead: set = set()  # (cell, section) that can never work again

    for candidate, key in entries:
        if not any(need):
            break
        available[key] -= 1
        if candidate.question_id in used:
            continue
        sections = solver.sections_for(key)
        rng.shuffle(sections)
        for section in sections:
            slots = (section, *key[2])
            if (key, section) in dead or any(need[s] == 0 for s in slots):
                continue
            after = tuple(n - (i in slots) for i, n in enumerate(need))
            if solver.feasible(available, after):
                need = after
                chosen[section].append(candidate)
                used.add(candidate.question_id)
                break
            dead.add((key, section))

    if any(need):  # unreachable if the feasibility check is correct
        raise Unsatisfiable("Selection could not be completed")

    result = []
    for index, questions in enumerate(chosen):
        rng.shuffle(questions)
        for c in questions:
            keys = list(c.option_keys)
            if shuffle_options and c.question_type in ("mcq", "multiple_select"):
                rng.shuffle(keys)
            result.append(Selected(c, index, tuple(keys)))
    return result
