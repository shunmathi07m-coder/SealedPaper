"""SQLAlchemy 2.0 models. All tables are prefixed `vg_`; host tables are untouched.
Host identifiers are stored as strings (no cross-module foreign keys)."""
from datetime import datetime, timezone

from sqlalchemy import (JSON, DateTime, ForeignKey, Integer, LargeBinary, String,
                        UniqueConstraint)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

Json = JSON().with_variant(JSONB(), "postgresql")


class UTCDateTime(TypeDecorator):
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


class Base(DeclarativeBase):
    pass


ID = String(64)
HASH = String(64)


class BankCommitment(Base):
    __tablename__ = "vg_question_bank_commitments"
    __table_args__ = (UniqueConstraint("question_bank_id", "version"),)
    id: Mapped[str] = mapped_column(ID, primary_key=True)
    question_bank_id: Mapped[str] = mapped_column(ID)
    version: Mapped[str] = mapped_column(String(64))
    content_hash: Mapped[str] = mapped_column(HASH)
    encrypted_content: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[str] = mapped_column(ID)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class BlueprintCommitment(Base):
    __tablename__ = "vg_blueprint_commitments"
    __table_args__ = (UniqueConstraint("blueprint_id", "version"),)
    id: Mapped[str] = mapped_column(ID, primary_key=True)
    blueprint_id: Mapped[str] = mapped_column(ID)
    version: Mapped[str] = mapped_column(String(64))
    exam_id: Mapped[str] = mapped_column(ID)
    content_hash: Mapped[str] = mapped_column(HASH)
    encrypted_content: Mapped[bytes] = mapped_column(LargeBinary)
    created_by: Mapped[str] = mapped_column(ID)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class RandomnessSession(Base):
    __tablename__ = "vg_randomness_sessions"
    __table_args__ = (UniqueConstraint("exam_id", "attempt_number"),)
    id: Mapped[str] = mapped_column(ID, primary_key=True)
    exam_id: Mapped[str] = mapped_column(ID, index=True)
    paper_id: Mapped[str] = mapped_column(ID, index=True)
    generation_id: Mapped[str] = mapped_column(ID, index=True)
    # Equals generation_id while the session is live or derived, NULL once failed.
    active_generation_id: Mapped[str | None] = mapped_column(ID, unique=True)
    attempt_number: Mapped[int] = mapped_column(Integer)
    bank_commitment_id: Mapped[str] = mapped_column(ForeignKey("vg_question_bank_commitments.id"))
    blueprint_commitment_id: Mapped[str] = mapped_column(ForeignKey("vg_blueprint_commitments.id"))
    context: Mapped[dict] = mapped_column(Json)
    server_commitment: Mapped[str] = mapped_column(HASH, unique=True)
    server_fingerprint: Mapped[str] = mapped_column(HASH, unique=True)
    encrypted_server_secret: Mapped[bytes] = mapped_column(LargeBinary)
    prior_sessions: Mapped[list] = mapped_column(Json)
    status: Mapped[str] = mapped_column(String(32))
    failure_reason: Mapped[str | None] = mapped_column(String(200))
    created_by: Mapped[str] = mapped_column(ID)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    commit_deadline: Mapped[datetime] = mapped_column(UTCDateTime)
    reveal_deadline: Mapped[datetime | None] = mapped_column(UTCDateTime)
    release_not_before: Mapped[datetime] = mapped_column(UTCDateTime)
    released_by: Mapped[str | None] = mapped_column(ID)
    released_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class RandomnessContribution(Base):
    __tablename__ = "vg_randomness_contributions"
    id: Mapped[str] = mapped_column(ID, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("vg_randomness_sessions.id"), unique=True)
    contributor_id: Mapped[str] = mapped_column(ID)
    commitment: Mapped[str] = mapped_column(HASH, unique=True)
    signature: Mapped[str] = mapped_column(String(128))
    encrypted_entropy: Mapped[bytes | None] = mapped_column(LargeBinary)
    entropy_fingerprint: Mapped[str | None] = mapped_column(HASH, unique=True)
    submitted_at: Mapped[datetime] = mapped_column(UTCDateTime)
    revealed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class SeedCommitment(Base):
    __tablename__ = "vg_seed_commitments"
    seed_id: Mapped[str] = mapped_column(ID, primary_key=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("vg_randomness_sessions.id"), unique=True)
    generation_id: Mapped[str] = mapped_column(ID, unique=True)
    commitment: Mapped[str] = mapped_column(HASH, unique=True)
    seed_fingerprint: Mapped[str] = mapped_column(HASH, unique=True)
    external_value: Mapped[str | None] = mapped_column(String(256))
    external_proof: Mapped[str | None] = mapped_column(String(4096))
    derived_at: Mapped[datetime] = mapped_column(UTCDateTime)


class ProofManifest(Base):
    __tablename__ = "vg_proof_manifests"
    generation_id: Mapped[str] = mapped_column(ID, primary_key=True)
    paper_id: Mapped[str] = mapped_column(ID, index=True)
    exam_id: Mapped[str] = mapped_column(ID, index=True)
    session_id: Mapped[str] = mapped_column(ForeignKey("vg_randomness_sessions.id"), unique=True)
    manifest: Mapped[dict] = mapped_column(Json)
    manifest_hash: Mapped[str] = mapped_column(HASH, unique=True)
    signature: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class VerificationReport(Base):
    __tablename__ = "vg_verification_reports"
    id: Mapped[str] = mapped_column(ID, primary_key=True)
    generation_id: Mapped[str] = mapped_column(ID, index=True)
    exam_id: Mapped[str] = mapped_column(ID)
    status: Mapped[str] = mapped_column(String(16))
    report: Mapped[dict] = mapped_column(Json)
    created_by: Mapped[str] = mapped_column(ID)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
