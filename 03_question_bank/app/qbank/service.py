"""Business rules. Every write locks the bank row, so versions never race."""
import hashlib
import json
import unicodedata
from datetime import UTC

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.integration import Base, Principal
from app.qbank.errors import QBankError, not_found
from app.qbank.models import (
    BankStatus, BankVersion, ExamQuestionBank, Question, QuestionBank, QuestionStatus,
    QuestionVersion,
)
from app.qbank.permissions import Perm, has
from app.qbank.schemas import BankCreate, BankUpdate, QuestionInput, QuestionUpdate

TRANSITIONS = {
    BankStatus.DRAFT: {BankStatus.UNDER_REVIEW, BankStatus.ARCHIVED},
    BankStatus.UNDER_REVIEW: {BankStatus.DRAFT, BankStatus.APPROVED, BankStatus.ARCHIVED},
    BankStatus.APPROVED: {BankStatus.DRAFT, BankStatus.ARCHIVED},
    BankStatus.ARCHIVED: {BankStatus.DRAFT},
}
QUESTION_FIELDS = tuple(QuestionInput.model_fields)


def content_hash(data: QuestionInput) -> str:
    """Duplicate-detection key: type, question text and the set of option texts."""
    def norm(s: str) -> str:
        return " ".join(unicodedata.normalize("NFC", s).split())

    key = [data.question_type.value, norm(data.question_text).casefold(),
           sorted(norm(o.text) for o in data.options)]
    return hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()


def get_bank(db: Session, bank_id: int, user: Principal, lock: bool = False) -> QuestionBank:
    bank = db.get(QuestionBank, bank_id, with_for_update=lock, populate_existing=lock)
    # Hide unapproved banks from restricted readers rather than revealing they exist.
    if bank is None or (not has(user, Perm.BANK_READ) and bank.status != BankStatus.APPROVED):
        raise not_found("Question bank")
    return bank


def editable_bank(db: Session, bank_id: int, user: Principal) -> QuestionBank:
    bank = get_bank(db, bank_id, user, lock=True)
    if bank.status in (BankStatus.APPROVED, BankStatus.ARCHIVED):
        raise QBankError(409, "bank_locked",
                         f"Bank is {bank.status}; move it back to draft before editing")
    return bank


def _bank_data(bank: QuestionBank) -> dict:
    keys = ("question_bank_id", "name", "subject", "exam_category", "description",
            "academic_level", "created_by")
    data = {k: getattr(bank, k) for k in keys}
    data["created_at"] = bank.created_at.astimezone(UTC).isoformat()
    return data


def record_bank_version(db: Session, bank: QuestionBank, user: Principal, bump=True) -> None:
    if bump:
        bank.version += 1
        bank.updated_at = func.now()
    db.flush()
    db.refresh(bank)
    manifest = db.execute(
        select(Question.question_id, Question.version)
        .where(Question.question_bank_id == bank.question_bank_id,
               Question.status != QuestionStatus.ARCHIVED)
        .order_by(Question.question_id)).all()
    db.add(BankVersion(question_bank_id=bank.question_bank_id, version=bank.version,
                       bank_data=_bank_data(bank), manifest=[list(r) for r in manifest],
                       changed_by=user.user_id))


def _record_question_version(db: Session, q: Question, user: Principal) -> None:
    data = {
        "question_id": q.question_id, "version": q.version,
        "question_type": q.question_type, "question_text": q.question_text,
        "subject": q.subject, "topic": q.topic, "difficulty": q.difficulty,
        "marks": f"{q.marks:.2f}", "negative_marks": f"{q.negative_marks:.2f}",
        "options": q.options, "correct_answer": q.correct_answer,
        "explanation": q.explanation, "tags": q.tags,
    }
    db.add(QuestionVersion(question_id=q.question_id, version=q.version,
                           data=data, changed_by=user.user_id))


def _check_name_free(db: Session, name: str, subject: str, exclude: int | None = None) -> None:
    stmt = select(QuestionBank.question_bank_id).where(
        func.lower(QuestionBank.name) == name.lower(),
        func.lower(QuestionBank.subject) == subject.lower(),
        QuestionBank.status != BankStatus.ARCHIVED)
    if exclude:
        stmt = stmt.where(QuestionBank.question_bank_id != exclude)
    if db.scalar(stmt):
        raise QBankError(409, "duplicate_bank", "A bank with this name and subject exists")


def create_bank(db: Session, data: BankCreate, user: Principal) -> QuestionBank:
    _check_name_free(db, data.name, data.subject)
    bank = QuestionBank(**data.model_dump(), created_by=user.user_id, version=1)
    db.add(bank)
    record_bank_version(db, bank, user, bump=False)
    db.commit()
    return bank


def update_bank(db: Session, bank_id: int, data: BankUpdate, user: Principal) -> QuestionBank:
    bank = editable_bank(db, bank_id, user)
    changes = {k: v for k, v in data.model_dump(exclude_unset=True).items()
               if getattr(bank, k) != v}
    if changes:
        _check_name_free(db, changes.get("name", bank.name),
                         changes.get("subject", bank.subject), bank_id)
        for key, value in changes.items():
            setattr(bank, key, value)
        record_bank_version(db, bank, user)
    db.commit()
    return bank


def change_status(db: Session, bank_id: int, new: BankStatus, user: Principal) -> QuestionBank:
    bank = get_bank(db, bank_id, user, lock=True)
    if new not in TRANSITIONS[BankStatus(bank.status)]:
        raise QBankError(409, "invalid_transition", f"Cannot move from {bank.status} to {new}")
    if new in (BankStatus.UNDER_REVIEW, BankStatus.APPROVED):
        counts = dict(db.execute(
            select(Question.status, func.count()).where(Question.question_bank_id == bank_id)
            .group_by(Question.status)).all())
        if not counts.get(QuestionStatus.ACTIVE) or counts.get(QuestionStatus.DRAFT):
            raise QBankError(409, "bank_not_ready",
                             "Bank needs at least one active question and no draft questions")
    if bank.status == BankStatus.ARCHIVED:
        _check_name_free(db, bank.name, bank.subject, bank_id)
    bank.status = new
    db.commit()
    db.refresh(bank)
    return bank


def get_question(db: Session, question_id: int, user: Principal) -> Question:
    q = db.get(Question, question_id)
    if q is None:
        raise not_found("Question")
    if not has(user, Perm.BANK_READ) and (
            q.status != QuestionStatus.ACTIVE or q.bank.status != BankStatus.APPROVED):
        raise not_found("Question")
    return q


def find_duplicate(db: Session, bank_id: int, digest: str, exclude: int | None = None) -> int | None:
    stmt = select(Question.question_id).where(
        Question.question_bank_id == bank_id, Question.content_hash == digest,
        Question.status != QuestionStatus.ARCHIVED)
    if exclude:
        stmt = stmt.where(Question.question_id != exclude)
    return db.scalar(stmt)


def insert_question(db: Session, bank: QuestionBank, data: QuestionInput,
                    user: Principal) -> Question:
    """Add one question without committing or bumping the bank version."""
    digest = content_hash(data)
    existing = find_duplicate(db, bank.question_bank_id, digest)
    if existing:
        raise QBankError(409, "duplicate_question", "This question is already in the bank",
                         {"question_id": existing})
    values = data.model_dump(mode="python")
    values["subject"] = values["subject"] or bank.subject
    q = Question(**values, question_bank_id=bank.question_bank_id, content_hash=digest,
                 created_by=user.user_id, version=1)
    db.add(q)
    db.flush()
    db.refresh(q)
    _record_question_version(db, q, user)
    return q


def add_question(db: Session, bank_id: int, data: QuestionInput, user: Principal) -> Question:
    bank = editable_bank(db, bank_id, user)
    q = insert_question(db, bank, data, user)
    record_bank_version(db, bank, user)
    db.commit()
    return q


def update_question(db: Session, question_id: int, patch: QuestionUpdate,
                    user: Principal) -> Question:
    q = get_question(db, question_id, user)
    bank = editable_bank(db, q.question_bank_id, user)
    db.refresh(q)  # re-read now that the bank is locked
    if q.status == QuestionStatus.ARCHIVED:
        raise QBankError(409, "question_archived", "Archived questions cannot be edited")
    current = {f: getattr(q, f) for f in QUESTION_FIELDS}
    changes = patch.model_dump(exclude_unset=True)
    new_type = changes.get("question_type")
    if new_type and new_type != q.question_type:
        current["options"], current["correct_answer"] = [], None
    try:
        merged = QuestionInput.model_validate({**current, **changes})
    except ValidationError as exc:
        raise QBankError(422, "validation_error", "Updated question is not valid",
                         [{"field": ".".join(map(str, e["loc"])), "message": e["msg"]}
                          for e in exc.errors()]) from None
    values = merged.model_dump(mode="python")
    values["subject"] = values["subject"] or bank.subject
    if all(getattr(q, k) == v for k, v in values.items()):
        db.commit()
        return q
    digest = content_hash(merged)
    other = find_duplicate(db, bank.question_bank_id, digest, exclude=question_id)
    if other:
        raise QBankError(409, "duplicate_question", "This question is already in the bank",
                         {"question_id": other})
    for key, value in values.items():
        setattr(q, key, value)
    q.content_hash = digest
    q.version += 1
    db.flush()
    db.refresh(q)
    _record_question_version(db, q, user)
    record_bank_version(db, bank, user)
    db.commit()
    return q


def archive_question(db: Session, question_id: int, user: Principal) -> Question:
    q = get_question(db, question_id, user)
    bank = editable_bank(db, q.question_bank_id, user)
    db.refresh(q)
    if q.status != QuestionStatus.ARCHIVED:
        q.status = QuestionStatus.ARCHIVED
        q.version += 1
        db.flush()
        db.refresh(q)
        _record_question_version(db, q, user)
        record_bank_version(db, bank, user)
    db.commit()
    return q


def assign_exam(db: Session, bank_id: int, exam_id: int, user: Principal) -> ExamQuestionBank:
    bank = get_bank(db, bank_id, user, lock=True)
    if bank.status != BankStatus.APPROVED:
        raise QBankError(409, "bank_not_approved", "Only approved banks can be assigned")
    exams = Base.metadata.tables["exams"]
    if db.execute(select(exams.c.exam_id).where(exams.c.exam_id == exam_id)).first() is None:
        raise not_found("Examination")
    if db.get(ExamQuestionBank, (exam_id, bank_id)):
        raise QBankError(409, "already_assigned", "Bank is already assigned to this exam")
    link = ExamQuestionBank(exam_id=exam_id, question_bank_id=bank_id,
                            assigned_version=bank.version, assigned_by=user.user_id)
    db.add(link)
    db.commit()
    db.refresh(link)
    return link
