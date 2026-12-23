from datetime import datetime

from sqlalchemy import (
    DateTime, ForeignKey, ForeignKeyConstraint, String, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.integration import Base

OWN_TABLES = {"exam_blueprints", "exam_blueprint_versions", "generated_papers",
              "paper_questions"}


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _user() -> Mapped[int]:
    return mapped_column(ForeignKey("users.user_id", ondelete="RESTRICT"))


class Blueprint(Base):
    __tablename__ = "exam_blueprints"

    blueprint_id: Mapped[int] = mapped_column(primary_key=True)
    exam_id: Mapped[int] = mapped_column(
        ForeignKey("exams.exam_id", ondelete="RESTRICT"), index=True)
    question_bank_id: Mapped[int] = mapped_column(
        ForeignKey("question_banks.question_bank_id", ondelete="RESTRICT"), index=True)
    version: Mapped[int] = mapped_column(default=1)
    created_by: Mapped[int] = _user()
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class BlueprintVersion(Base):
    __tablename__ = "exam_blueprint_versions"

    blueprint_id: Mapped[int] = mapped_column(
        ForeignKey("exam_blueprints.blueprint_id", ondelete="RESTRICT"), primary_key=True)
    version: Mapped[int] = mapped_column(primary_key=True)
    config: Mapped[dict] = mapped_column(JSONB)
    created_by: Mapped[int] = _user()
    created_at: Mapped[datetime] = _now()


class Paper(Base):
    """One row per generated paper; it is also that paper's generation record."""

    __tablename__ = "generated_papers"
    __table_args__ = (
        ForeignKeyConstraint(
            ["blueprint_id", "blueprint_version"],
            ["exam_blueprint_versions.blueprint_id", "exam_blueprint_versions.version"]),
        ForeignKeyConstraint(
            ["question_bank_id", "question_bank_version"],
            ["question_bank_versions.question_bank_id", "question_bank_versions.version"]),
        UniqueConstraint("blueprint_id", "arrangement_digest", name="uq_paper_arrangement"),
        UniqueConstraint("blueprint_id", "set_number", name="uq_paper_set_number"),
    )

    paper_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    generation_id: Mapped[str] = mapped_column(String(36), unique=True)
    batch_id: Mapped[str] = mapped_column(String(36), index=True)
    exam_id: Mapped[int] = mapped_column(
        ForeignKey("exams.exam_id", ondelete="RESTRICT"), index=True)
    blueprint_id: Mapped[int] = mapped_column(index=True)
    blueprint_version: Mapped[int]
    question_bank_id: Mapped[int]
    question_bank_version: Mapped[int]
    set_number: Mapped[int]
    algorithm_version: Mapped[str] = mapped_column(String(30))
    shuffle_options: Mapped[bool]
    seed_source: Mapped[str] = mapped_column(String(10))
    seed_id: Mapped[str] = mapped_column(String(36))
    seed_reference: Mapped[str | None] = mapped_column(String(200))
    seed_digest: Mapped[str] = mapped_column(String(64))  # internal; never serialised
    variant_index: Mapped[int]
    attempt: Mapped[int]
    total_marks: Mapped[str] = mapped_column(String(20))
    arrangement_digest: Mapped[str] = mapped_column(String(64))
    selection_digest: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[int] = _user()
    created_at: Mapped[datetime] = _now()


class PaperQuestion(Base):
    __tablename__ = "paper_questions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["question_id", "question_version"],
            ["question_versions.question_id", "question_versions.version"]),
        UniqueConstraint("paper_id", "question_id", name="uq_paper_question_once"),
    )

    paper_id: Mapped[str] = mapped_column(
        ForeignKey("generated_papers.paper_id", ondelete="RESTRICT"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    section_index: Mapped[int]
    question_id: Mapped[int]
    question_version: Mapped[int]
    option_order: Mapped[list[str]] = mapped_column(JSONB)
