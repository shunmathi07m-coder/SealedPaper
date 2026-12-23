from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, Index, Numeric, String, Text, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.integration import Base


class BankStatus(StrEnum):
    DRAFT = "draft"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    ARCHIVED = "archived"


class QuestionStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


class QuestionType(StrEnum):
    MCQ = "mcq"
    MULTIPLE_SELECT = "multiple_select"
    TRUE_FALSE = "true_false"
    SHORT_ANSWER = "short_answer"
    DESCRIPTIVE = "descriptive"


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


def _in(column: str, enum: type[StrEnum]) -> str:
    values = ", ".join(f"'{e.value}'" for e in enum)
    return f"{column} IN ({values})"


def _now_column(**kw) -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, **kw)


class QuestionBank(Base):
    __tablename__ = "question_banks"
    __table_args__ = (
        CheckConstraint(_in("status", BankStatus), name="status"),
        CheckConstraint("version >= 1", name="version"),
        Index("uq_question_banks_live_name", text("lower(name)"), text("lower(subject)"),
              unique=True, postgresql_where=text("status <> 'archived'")),
        Index("ix_question_banks_filter", "subject", "exam_category", "status"),
    )

    question_bank_id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(100))
    exam_category: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    academic_level: Mapped[str] = mapped_column(String(100))
    version: Mapped[int] = mapped_column(default=1)
    status: Mapped[str] = mapped_column(String(20), default=BankStatus.DRAFT)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = _now_column()
    updated_at: Mapped[datetime] = _now_column(onupdate=func.now())

    questions: Mapped[list["Question"]] = relationship(back_populates="bank")


class Question(Base):
    __tablename__ = "questions"
    __table_args__ = (
        CheckConstraint(_in("status", QuestionStatus), name="status"),
        CheckConstraint(_in("question_type", QuestionType), name="type"),
        CheckConstraint(_in("difficulty", Difficulty), name="difficulty"),
        CheckConstraint("marks > 0", name="marks"),
        CheckConstraint("negative_marks >= 0 AND negative_marks <= marks", name="negative_marks"),
        Index("uq_questions_live_content", "question_bank_id", "content_hash",
              unique=True, postgresql_where=text("status <> 'archived'")),
        Index("ix_questions_filter", "question_bank_id", "status", "difficulty", "question_type"),
        Index("ix_questions_subject_topic", "subject", "topic"),
        Index("ix_questions_tags", "tags", postgresql_using="gin"),
    )

    question_id: Mapped[int] = mapped_column(primary_key=True)
    question_bank_id: Mapped[int] = mapped_column(
        ForeignKey("question_banks.question_bank_id", ondelete="RESTRICT"))
    question_text: Mapped[str] = mapped_column(Text)
    question_type: Mapped[str] = mapped_column(String(20))
    subject: Mapped[str] = mapped_column(String(100))
    topic: Mapped[str] = mapped_column(String(100))
    difficulty: Mapped[str] = mapped_column(String(10))
    marks: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    negative_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"))
    options: Mapped[list[dict[str, str]]] = mapped_column(JSONB, default=list)
    correct_answer: Mapped[Any] = mapped_column(JSONB(none_as_null=True), nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text)
    tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(10), default=QuestionStatus.ACTIVE)
    version: Mapped[int] = mapped_column(default=1)
    content_hash: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = _now_column()
    updated_at: Mapped[datetime] = _now_column(onupdate=func.now())

    bank: Mapped[QuestionBank] = relationship(back_populates="questions")


class QuestionVersion(Base):
    """Immutable copy of a question at each version."""

    __tablename__ = "question_versions"

    question_id: Mapped[int] = mapped_column(
        ForeignKey("questions.question_id", ondelete="RESTRICT"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[dict] = mapped_column(JSONB)
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = _now_column()


class BankVersion(Base):
    """Immutable bank metadata plus the [question_id, version] manifest."""

    __tablename__ = "question_bank_versions"

    question_bank_id: Mapped[int] = mapped_column(
        ForeignKey("question_banks.question_bank_id", ondelete="RESTRICT"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    bank_data: Mapped[dict] = mapped_column(JSONB)
    manifest: Mapped[list] = mapped_column(JSONB)
    changed_by: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = _now_column()


class ExamQuestionBank(Base):
    __tablename__ = "exam_question_banks"

    exam_id: Mapped[int] = mapped_column(
        ForeignKey("exams.exam_id", ondelete="CASCADE"), primary_key=True)
    question_bank_id: Mapped[int] = mapped_column(
        ForeignKey("question_banks.question_bank_id", ondelete="RESTRICT"),
        primary_key=True, index=True)
    assigned_version: Mapped[int]
    assigned_by: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = _now_column()


class ImportBatch(Base):
    __tablename__ = "question_import_batches"

    batch_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    question_bank_id: Mapped[int] = mapped_column(
        ForeignKey("question_banks.question_bank_id", ondelete="CASCADE"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"))
    rows: Mapped[list] = mapped_column(JSONB)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now_column()
