from typing import Literal

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import config
from app.integration import Principal, get_db
from app.qbank import service, transfer
from app.qbank.errors import EnvelopeRoute, not_found, ok
from app.qbank.models import (
    BankStatus, BankVersion, Difficulty, ExamQuestionBank, Question, QuestionBank,
    QuestionStatus, QuestionType, QuestionVersion,
)
from app.qbank.permissions import Perm, can_read, has, require
from app.qbank.schemas import (
    Assignment, BankCreate, BankOut, BankUpdate, ImportConfirm, QuestionInput, QuestionOut,
    QuestionUpdate, QuestionWithAnswerOut, StatusChange,
)
from app.qbank.snapshot import build_snapshot

router = APIRouter(route_class=EnvelopeRoute, tags=["Question Bank"])


def bank_out(bank: QuestionBank) -> dict:
    return BankOut.model_validate(bank).model_dump(mode="json")


def question_out(q: Question, user: Principal) -> dict:
    schema = QuestionWithAnswerOut if has(user, Perm.ANSWER_READ) else QuestionOut
    return schema.model_validate(q).model_dump(mode="json")


class Page:
    def __init__(self, page: int = Query(1, ge=1, le=1_000_000),
                 page_size: int = Query(20, ge=1, le=100)):
        self.page, self.size = page, page_size

    def run(self, db: Session, stmt, serialise) -> dict:
        total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
        items = db.scalars(stmt.offset((self.page - 1) * self.size).limit(self.size))
        return ok([serialise(i) for i in items], {
            "page": self.page, "page_size": self.size, "total": total,
            "pages": (total + self.size - 1) // self.size})


def contains(column, value: str):
    return column.icontains(value, autoescape=True)


# ---------------------------------------------------------------- banks

@router.post("/question-banks", status_code=201)
def create_bank(body: BankCreate, db: Session = Depends(get_db),
                user: Principal = Depends(require(Perm.BANK_CREATE))):
    return ok(bank_out(service.create_bank(db, body, user)))


@router.get("/question-banks")
def list_banks(q: str | None = Query(None, max_length=200), subject: str | None = None,
               exam_category: str | None = None, academic_level: str | None = None,
               status: BankStatus | None = None, page: Page = Depends(),
               db: Session = Depends(get_db), user: Principal = Depends(can_read)):
    stmt = select(QuestionBank).order_by(QuestionBank.question_bank_id)
    if not has(user, Perm.BANK_READ):
        stmt = stmt.where(QuestionBank.status == BankStatus.APPROVED)
    if status:
        stmt = stmt.where(QuestionBank.status == status)
    else:
        stmt = stmt.where(QuestionBank.status != BankStatus.ARCHIVED)
    for column, value in ((QuestionBank.subject, subject),
                          (QuestionBank.exam_category, exam_category),
                          (QuestionBank.academic_level, academic_level)):
        if value:
            stmt = stmt.where(func.lower(column) == value.lower())
    if q:
        stmt = stmt.where(or_(contains(QuestionBank.name, q),
                              contains(QuestionBank.description, q)))
    return page.run(db, stmt, bank_out)


@router.get("/question-banks/{bank_id}")
def view_bank(bank_id: int, db: Session = Depends(get_db), user: Principal = Depends(can_read)):
    bank = service.get_bank(db, bank_id, user)
    count = db.scalar(select(func.count()).where(
        Question.question_bank_id == bank_id, Question.status != QuestionStatus.ARCHIVED))
    return ok({**bank_out(bank), "question_count": count})


@router.patch("/question-banks/{bank_id}")
def update_bank(bank_id: int, body: BankUpdate, db: Session = Depends(get_db),
                user: Principal = Depends(require(Perm.BANK_EDIT))):
    return ok(bank_out(service.update_bank(db, bank_id, body, user)))


@router.put("/question-banks/{bank_id}/status")
def set_status(bank_id: int, body: StatusChange, db: Session = Depends(get_db),
               user: Principal = Depends(require(Perm.BANK_EDIT))):
    return ok(bank_out(service.change_status(db, bank_id, body.status, user)))


@router.delete("/question-banks/{bank_id}")
def archive_bank(bank_id: int, db: Session = Depends(get_db),
                 user: Principal = Depends(require(Perm.BANK_EDIT))):
    """Archives; banks are never hard-deleted, so history stays verifiable."""
    bank = service.get_bank(db, bank_id, user)
    if bank.status != BankStatus.ARCHIVED:
        bank = service.change_status(db, bank_id, BankStatus.ARCHIVED, user)
    return ok(bank_out(bank))


@router.get("/question-banks/{bank_id}/versions")
def bank_versions(bank_id: int, page: Page = Depends(), db: Session = Depends(get_db),
                  user: Principal = Depends(require(Perm.BANK_READ))):
    service.get_bank(db, bank_id, user)
    stmt = select(BankVersion).where(BankVersion.question_bank_id == bank_id).order_by(
        BankVersion.version.desc())
    return page.run(db, stmt, lambda v: {
        "version": v.version, "changed_by": v.changed_by,
        "created_at": v.created_at.isoformat(), "question_count": len(v.manifest),
        "questions": [{"question_id": i, "version": n} for i, n in v.manifest]})


# ---------------------------------------------------------------- exams

@router.post("/question-banks/{bank_id}/exams", status_code=201)
def assign(bank_id: int, body: Assignment, db: Session = Depends(get_db),
           user: Principal = Depends(require(Perm.BANK_ASSIGN))):
    link = service.assign_exam(db, bank_id, body.exam_id, user)
    return ok({"exam_id": link.exam_id, "question_bank_id": bank_id,
               "assigned_version": link.assigned_version})


@router.delete("/question-banks/{bank_id}/exams/{exam_id}")
def unassign(bank_id: int, exam_id: int, db: Session = Depends(get_db),
             user: Principal = Depends(require(Perm.BANK_ASSIGN))):
    link = db.get(ExamQuestionBank, (exam_id, bank_id))
    if link is None:
        raise not_found("Assignment")
    db.delete(link)
    db.commit()
    return ok({"exam_id": exam_id, "question_bank_id": bank_id, "removed": True})


@router.get("/exams/{exam_id}/question-banks")
def exam_banks(exam_id: int, db: Session = Depends(get_db),
               user: Principal = Depends(can_read)):
    stmt = (select(ExamQuestionBank, QuestionBank).join(
        QuestionBank, QuestionBank.question_bank_id == ExamQuestionBank.question_bank_id)
        .where(ExamQuestionBank.exam_id == exam_id)
        .order_by(QuestionBank.question_bank_id))
    if not has(user, Perm.BANK_READ):
        stmt = stmt.where(QuestionBank.status == BankStatus.APPROVED)
    return ok([{**bank_out(bank), "assigned_version": link.assigned_version}
               for link, bank in db.execute(stmt)])


# ---------------------------------------------------------------- questions

class Filters:
    def __init__(self, q: str | None = Query(None, max_length=200), subject: str | None = None,
                 topic: str | None = None, difficulty: Difficulty | None = None,
                 question_type: QuestionType | None = None,
                 marks: float | None = Query(None, gt=0, le=1000),
                 exam_category: str | None = None,
                 tags: list[str] | None = Query(None, description="All tags must match"),
                 status: QuestionStatus | None = None):
        self.__dict__.update({k: v for k, v in locals().items() if k != "self"})

    def apply(self, stmt, user: Principal):
        stmt = stmt.join(QuestionBank).order_by(Question.question_id)
        if not has(user, Perm.BANK_READ):
            stmt = stmt.where(QuestionBank.status == BankStatus.APPROVED,
                              Question.status == QuestionStatus.ACTIVE)
        if self.status:
            stmt = stmt.where(Question.status == self.status)
        else:
            stmt = stmt.where(Question.status != QuestionStatus.ARCHIVED,
                              QuestionBank.status != BankStatus.ARCHIVED)
        for column, value in ((Question.subject, self.subject), (Question.topic, self.topic),
                              (QuestionBank.exam_category, self.exam_category)):
            if value:
                stmt = stmt.where(func.lower(column) == value.lower())
        for column, value in ((Question.difficulty, self.difficulty),
                              (Question.question_type, self.question_type),
                              (Question.marks, self.marks)):
            if value is not None:
                stmt = stmt.where(column == value)
        if self.tags:
            stmt = stmt.where(Question.tags.contains([t.strip().lower() for t in self.tags]))
        if self.q:  # never searches answers or explanations
            stmt = stmt.where(or_(contains(Question.question_text, self.q),
                                  contains(Question.topic, self.q)))
        return stmt


@router.get("/questions")
def search_questions(filters: Filters = Depends(), page: Page = Depends(),
                     db: Session = Depends(get_db), user: Principal = Depends(can_read)):
    return page.run(db, filters.apply(select(Question), user),
                    lambda q: question_out(q, user))


@router.get("/question-banks/{bank_id}/questions")
def list_questions(bank_id: int, filters: Filters = Depends(), page: Page = Depends(),
                   db: Session = Depends(get_db), user: Principal = Depends(can_read)):
    service.get_bank(db, bank_id, user)
    stmt = filters.apply(select(Question), user).where(Question.question_bank_id == bank_id)
    return page.run(db, stmt, lambda q: question_out(q, user))


@router.post("/question-banks/{bank_id}/questions", status_code=201)
def add_question(bank_id: int, body: QuestionInput, db: Session = Depends(get_db),
                 user: Principal = Depends(require(Perm.QUESTION_WRITE))):
    return ok(question_out(service.add_question(db, bank_id, body, user), user))


@router.get("/questions/{question_id}")
def view_question(question_id: int, db: Session = Depends(get_db),
                  user: Principal = Depends(can_read)):
    return ok(question_out(service.get_question(db, question_id, user), user))


@router.patch("/questions/{question_id}")
def update_question(question_id: int, body: QuestionUpdate, db: Session = Depends(get_db),
                    user: Principal = Depends(require(Perm.QUESTION_WRITE))):
    return ok(question_out(service.update_question(db, question_id, body, user), user))


@router.delete("/questions/{question_id}")
def archive_question(question_id: int, db: Session = Depends(get_db),
                     user: Principal = Depends(require(Perm.QUESTION_WRITE))):
    return ok(question_out(service.archive_question(db, question_id, user), user))


@router.get("/questions/{question_id}/versions")
def question_versions(question_id: int, db: Session = Depends(get_db),
                      user: Principal = Depends(require(Perm.BANK_READ))):
    service.get_question(db, question_id, user)
    rows = db.scalars(select(QuestionVersion).where(
        QuestionVersion.question_id == question_id).order_by(QuestionVersion.version.desc()))
    hidden = set() if has(user, Perm.ANSWER_READ) else {"correct_answer", "explanation"}
    return ok([{**{k: v for k, v in r.data.items() if k not in hidden},
                "changed_by": r.changed_by, "created_at": r.created_at.isoformat()}
               for r in rows])


# ---------------------------------------------------------------- import / export / snapshot

@router.post("/question-banks/{bank_id}/imports", status_code=201)
def preview_import(bank_id: int, file: UploadFile = File(...), db: Session = Depends(get_db),
                   user: Principal = Depends(require(Perm.IMPORT))):
    content = file.file.read(config.MAX_IMPORT_BYTES + 1)
    return ok(transfer.preview(db, bank_id, file.filename or "", content, user))


@router.post("/question-banks/{bank_id}/imports/{batch_id}/confirm", status_code=201)
def confirm_import(bank_id: int, batch_id: str, body: ImportConfirm,
                   db: Session = Depends(get_db),
                   user: Principal = Depends(require(Perm.IMPORT))):
    return ok(transfer.confirm(db, bank_id, batch_id, body.skip_invalid, user))


@router.get("/question-banks/{bank_id}/export")
def export_bank(bank_id: int, format: Literal["json", "csv", "xlsx"] = "json",
                db: Session = Depends(get_db),
                user: Principal = Depends(require(Perm.EXPORT))):
    """Includes correct answers: restricted to the export permission."""
    bank = service.get_bank(db, bank_id, user)
    content, media_type = transfer.export(db, bank, format)
    filename = f"question_bank_{bank_id}_v{bank.version}.{format}"
    return Response(content, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "no-store"})


@router.get("/question-banks/{bank_id}/snapshot")
def snapshot(bank_id: int, version: int | None = Query(None, ge=1),
             db: Session = Depends(get_db),
             user: Principal = Depends(require(Perm.SNAPSHOT))):
    """Raw canonical bytes (no envelope) so they can be hashed as received."""
    bank = service.get_bank(db, bank_id, user)
    content = build_snapshot(db, bank_id, version or bank.version)
    return Response(content, media_type="application/json", headers={"Cache-Control": "no-store"})
