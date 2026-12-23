import hashlib
import json
import uuid
from collections import Counter
from decimal import Decimal

from sqlalchemy import func, select as sql_select, tuple_
from sqlalchemy.orm import Session

from app.integration import Base, Principal
from app.papergen import engine
from app.papergen.models import Blueprint, BlueprintVersion, Paper, PaperQuestion
from app.papergen.schemas import BlueprintConfig
from app.papergen.seeds import SeededRandom, check_seed, new_seed, seed_digest
from app.qbank.errors import QBankError, not_found
from app.qbank.models import (
    BankStatus, BankVersion, ExamQuestionBank, QuestionBank, QuestionVersion,
)

MAX_ATTEMPTS = 50


def _check_references(db: Session, config: BlueprintConfig) -> None:
    exams = Base.metadata.tables["exams"]
    if db.execute(sql_select(exams.c.exam_id).where(
            exams.c.exam_id == config.exam_id)).first() is None:
        raise not_found("Examination")
    if db.get(QuestionBank, config.question_bank_id) is None:
        raise not_found("Question bank")


def get_blueprint(db: Session, blueprint_id: int, lock: bool = False) -> Blueprint:
    blueprint = db.get(Blueprint, blueprint_id, with_for_update=lock, populate_existing=lock)
    if blueprint is None:
        raise not_found("Blueprint")
    return blueprint


def load_config(db: Session, blueprint_id: int, version: int) -> BlueprintConfig:
    record = db.get(BlueprintVersion, (blueprint_id, version))
    if record is None:
        raise not_found("Blueprint version")
    return BlueprintConfig.model_validate(record.config)


def save_blueprint(db: Session, config: BlueprintConfig, user: Principal,
                   blueprint_id: int | None = None) -> Blueprint:
    _check_references(db, config)
    if blueprint_id is None:
        blueprint = Blueprint(exam_id=config.exam_id, question_bank_id=config.question_bank_id,
                              version=1, created_by=user.user_id)
        db.add(blueprint)
    else:
        blueprint = get_blueprint(db, blueprint_id, lock=True)
        if load_config(db, blueprint_id, blueprint.version) == config:
            db.commit()
            return blueprint
        blueprint.exam_id = config.exam_id
        blueprint.question_bank_id = config.question_bank_id
        blueprint.version += 1
        blueprint.updated_at = func.now()
    db.flush()
    db.add(BlueprintVersion(blueprint_id=blueprint.blueprint_id, version=blueprint.version,
                            config=config.model_dump(mode="json"), created_by=user.user_id))
    db.commit()
    db.refresh(blueprint)
    return blueprint


def load_pool(db: Session, bank_id: int, version: int) -> list[engine.Candidate]:
    """Questions exactly as they were at one immutable bank version."""
    record = db.get(BankVersion, (bank_id, version))
    if record is None:
        raise not_found("Bank version")
    if not record.manifest:
        return []
    rows = db.scalars(sql_select(QuestionVersion).where(
        tuple_(QuestionVersion.question_id, QuestionVersion.version)
        .in_([tuple(p) for p in record.manifest]))
        .order_by(QuestionVersion.question_id))
    return [engine.Candidate(
        question_id=r.question_id, version=r.version, difficulty=r.data["difficulty"],
        topic=r.data["topic"], question_type=r.data["question_type"],
        marks=Decimal(r.data["marks"]),
        option_keys=tuple(o["key"] for o in r.data["options"])) for r in rows]


def eligible_bank_version(db: Session, config: BlueprintConfig) -> int:
    """The bank must be approved now and assigned to the exam; use the assigned version."""
    bank = db.get(QuestionBank, config.question_bank_id, with_for_update={"read": True},
                  populate_existing=True)
    if bank is None:
        raise not_found("Question bank")
    if bank.status != BankStatus.APPROVED:
        raise QBankError(409, "bank_not_approved", f"Question bank is {bank.status}")
    link = db.get(ExamQuestionBank, (config.exam_id, config.question_bank_id))
    if link is None:
        raise QBankError(409, "bank_not_assigned", "Question bank is not assigned to this exam")
    if bank.subject.casefold() != config.subject.casefold():
        raise QBankError(409, "subject_mismatch",
                         f"Bank subject is '{bank.subject}', blueprint is '{config.subject}'")
    return link.assigned_version


def _as_error(exc: Exception) -> QBankError:
    if isinstance(exc, engine.TooComplex):
        return QBankError(422, "blueprint_too_complex",
                          "Could not decide feasibility; simplify the blueprint")
    return QBankError(422, "blueprint_unsatisfiable", str(exc), exc.shortages)


def check_blueprint(db: Session, blueprint_id: int) -> dict:
    blueprint = get_blueprint(db, blueprint_id)
    config = load_config(db, blueprint_id, blueprint.version)
    bank_version = eligible_bank_version(db, config)
    pool = load_pool(db, config.question_bank_id, bank_version)
    try:
        engine.check_feasible(config, pool)
    except (engine.Unsatisfiable, engine.TooComplex) as exc:
        raise _as_error(exc) from None
    return {"feasible": True, "blueprint_version": blueprint.version,
            "question_bank_version": bank_version, "pool_size": len(pool)}


def build(config: BlueprintConfig, pool: list, seed: bytes, *, blueprint_id: int,
          blueprint_version: int, bank_version: int, variant_index: int, attempt: int,
          shuffle_options: bool) -> list[engine.Selected]:
    """Everything that determines a paper, apart from the pool and config themselves."""
    context = "|".join(map(str, (
        engine.ALGORITHM_VERSION, blueprint_id, blueprint_version, config.question_bank_id,
        bank_version, variant_index, attempt, int(shuffle_options))))
    try:
        return engine.select(config, pool, SeededRandom(seed, context), shuffle_options)
    except (engine.Unsatisfiable, engine.TooComplex) as exc:
        raise _as_error(exc) from None


def _digest(value) -> str:
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def arrangement(selected: list) -> list:
    return [[s.section_index, s.candidate.question_id, list(s.option_order)] for s in selected]


def generate(db: Session, blueprint_id: int, user: Principal, *, count: int = 1,
             shuffle_options: bool = True, distinct_by: str = "arrangement",
             seed: bytes | None = None, seed_reference: str | None = None) -> list[Paper]:
    """All requested papers are saved, or none are."""
    external = seed is not None
    seed = check_seed(seed) if external else new_seed()
    digest = seed_digest(seed)
    blueprint = get_blueprint(db, blueprint_id, lock=True)  # serialises generation
    version = blueprint.version
    config = load_config(db, blueprint_id, version)
    bank_version = eligible_bank_version(db, config)
    pool = load_pool(db, config.question_bank_id, bank_version)

    existing = db.scalars(sql_select(Paper).where(Paper.blueprint_id == blueprint_id)).all()
    arrangements = {p.arrangement_digest: p for p in existing}
    selections = {p.selection_digest for p in existing}
    next_set = max((p.set_number for p in existing), default=0) + 1
    batch_id, seed_id = str(uuid.uuid4()), str(uuid.uuid4())
    papers = []

    for variant in range(count):
        for attempt in range(MAX_ATTEMPTS):
            selected = build(config, pool, seed, blueprint_id=blueprint_id,
                             blueprint_version=version, bank_version=bank_version,
                             variant_index=variant, attempt=attempt,
                             shuffle_options=shuffle_options)
            arranged = _digest(arrangement(selected))
            selection = _digest(sorted(s.candidate.question_id for s in selected))
            clash = arrangements.get(arranged)
            # Re-running the same external seed must not quietly yield a new paper.
            if clash and external and (clash.seed_digest, clash.variant_index) == (digest, variant):
                raise QBankError(409, "already_generated", "This seed already produced a paper",
                                 {"paper_id": clash.paper_id})
            if not clash and (distinct_by == "arrangement" or selection not in selections):
                break
        else:
            raise QBankError(409, "not_enough_variants",
                             f"Could not create {count} distinct papers from this pool")

        total = sum(config.sections[s.section_index].marks_per_question for s in selected)
        paper = Paper(
            paper_id=str(uuid.uuid4()), generation_id=str(uuid.uuid4()), batch_id=batch_id,
            exam_id=config.exam_id, blueprint_id=blueprint_id, blueprint_version=version,
            question_bank_id=config.question_bank_id, question_bank_version=bank_version,
            set_number=next_set + variant, algorithm_version=engine.ALGORITHM_VERSION,
            shuffle_options=shuffle_options, seed_source="external" if external else "system",
            seed_id=seed_id, seed_reference=seed_reference, seed_digest=digest,
            variant_index=variant, attempt=attempt, total_marks=f"{total:.2f}",
            arrangement_digest=arranged, selection_digest=selection, created_by=user.user_id)
        db.add(paper)
        db.flush()
        db.add_all(PaperQuestion(
            paper_id=paper.paper_id, position=position, section_index=s.section_index,
            question_id=s.candidate.question_id, question_version=s.candidate.version,
            option_order=list(s.option_order)) for position, s in enumerate(selected, start=1))
        arrangements[arranged] = paper
        selections.add(selection)
        papers.append(paper)

    db.commit()
    for paper in papers:
        db.refresh(paper)
    return papers


def get_paper(db: Session, paper_id: str) -> Paper:
    paper = db.get(Paper, paper_id)
    if paper is None:
        raise not_found("Paper")
    return paper


def _rows(db: Session, paper_id: str):
    return db.execute(
        sql_select(PaperQuestion, QuestionVersion.data).join(
            QuestionVersion,
            (QuestionVersion.question_id == PaperQuestion.question_id)
            & (QuestionVersion.version == PaperQuestion.question_version))
        .where(PaperQuestion.paper_id == paper_id).order_by(PaperQuestion.position)).all()


def summary(p: Paper) -> dict:
    keys = ("paper_id", "generation_id", "batch_id", "exam_id", "blueprint_id",
            "blueprint_version", "question_bank_id", "question_bank_version", "set_number",
            "total_marks", "seed_source", "created_by")
    return {**{k: getattr(p, k) for k in keys}, "created_at": p.created_at.isoformat()}


def paper_content(db: Session, paper: Paper, include_answers: bool) -> dict:
    """Paper as sat, for the PDF module. Options are relabelled A, B, C in paper order."""
    config = load_config(db, paper.blueprint_id, paper.blueprint_version)
    sections = [{"name": s.name, "instructions": s.instructions,
                 "marks_per_question": str(s.marks_per_question),
                 "negative_marks": str(s.negative_marks), "questions": []}
                for s in config.sections]
    for row, data in _rows(db, paper.paper_id):
        texts = {o["key"]: o["text"] for o in data["options"]}
        question = {
            "position": row.position, "question_id": row.question_id,
            "question_version": row.question_version, "question_type": data["question_type"],
            "question_text": data["question_text"],
            "options": [{"label": chr(65 + i), "key": key, "text": texts[key]}
                        for i, key in enumerate(row.option_order)],
        }
        if include_answers:
            answer = data["correct_answer"]
            if data["question_type"] in ("mcq", "multiple_select"):
                answer = sorted(chr(65 + row.option_order.index(k)) for k in answer)
            question["correct_answer"] = answer
            question["explanation"] = data["explanation"]
        sections[row.section_index]["questions"].append(question)
    return {**summary(paper), "exam_name": config.name, "subject": config.subject,
            "duration_minutes": config.duration_minutes, "sections": sections}


def manifest(db: Session, paper: Paper) -> dict:
    config = load_config(db, paper.blueprint_id, paper.blueprint_version)
    rows = _rows(db, paper.paper_id)
    keys = ("paper_id", "generation_id", "batch_id", "exam_id", "question_bank_id",
            "question_bank_version", "blueprint_id", "blueprint_version", "set_number")
    return {
        "manifest_version": 1,
        **{k: getattr(paper, k) for k in keys},
        "selected_question_ids": [r.question_id for r, _ in rows],
        "question_ordering": [{
            "position": r.position, "section": config.sections[r.section_index].name,
            "question_id": r.question_id, "question_version": r.question_version,
            "option_order": r.option_order} for r, _ in rows],
        "marks_distribution": {
            "total": paper.total_marks,
            "sections": [{"name": s.name, "questions": s.question_count,
                          "marks_per_question": str(s.marks_per_question),
                          "marks": str(s.question_count * s.marks_per_question)}
                         for s in config.sections]},
        "difficulty_distribution": dict(sorted(Counter(d["difficulty"] for _, d in rows).items())),
        "topic_distribution": dict(sorted(Counter(d["topic"] for _, d in rows).items())),
        "question_type_distribution": dict(
            sorted(Counter(d["question_type"] for _, d in rows).items())),
        "generation_timestamp": paper.created_at.isoformat(),
        "generation_algorithm_version": paper.algorithm_version,
        "shuffle_options": paper.shuffle_options,
        "seed": {"seed_id": paper.seed_id, "source": paper.seed_source,
                 "reference": paper.seed_reference, "variant_index": paper.variant_index,
                 "attempt": paper.attempt},
    }


def verify(db: Session, paper: Paper, seed: bytes) -> dict:
    """Regenerate from the pinned versions and the supplied seed. Saves nothing."""
    if paper.algorithm_version != engine.ALGORITHM_VERSION:
        raise QBankError(409, "algorithm_mismatch", "Paper used a different algorithm version")
    config = load_config(db, paper.blueprint_id, paper.blueprint_version)
    pool = load_pool(db, paper.question_bank_id, paper.question_bank_version)
    selected = build(config, pool, check_seed(seed), blueprint_id=paper.blueprint_id,
                     blueprint_version=paper.blueprint_version,
                     bank_version=paper.question_bank_version,
                     variant_index=paper.variant_index, attempt=paper.attempt,
                     shuffle_options=paper.shuffle_options)
    stored = [[r.section_index, r.question_id, r.option_order]
              for r, _ in _rows(db, paper.paper_id)]
    return {"paper_id": paper.paper_id, "matches": stored == arrangement(selected)}
