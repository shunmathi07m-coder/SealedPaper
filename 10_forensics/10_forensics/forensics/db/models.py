"""SQLAlchemy 2.0 models for forensic tables only. Existing tables are not recreated."""
from __future__ import annotations

from sqlalchemy import JSON, Float, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

Json = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    pass


def pk(size=36):
    return mapped_column(String(size), primary_key=True)


def inv_fk(**kw):
    return mapped_column(ForeignKey("forensic_investigations.investigation_id"), index=True, **kw)


def opt(size=64):
    return mapped_column(String(size), nullable=True)


class Investigation(Base):
    __tablename__ = "forensic_investigations"
    investigation_id: Mapped[str] = pk()
    investigator_id: Mapped[str] = mapped_column(String(64))
    analysis_status: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str | None] = opt()
    confidence_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    paper_id: Mapped[str | None] = opt()
    exam_id: Mapped[str | None] = opt()
    centre_id: Mapped[str | None] = opt()
    fingerprint_id: Mapped[str | None] = opt(128)
    generation_id: Mapped[str | None] = opt()
    created_at: Mapped[str] = mapped_column(String(40), index=True)


class Evidence(Base):
    __tablename__ = "forensic_evidence"
    evidence_id: Mapped[str] = pk()
    investigation_id: Mapped[str] = inv_fk(unique=True)
    original_filename: Mapped[str] = mapped_column(String(200))
    uploaded_file_hash: Mapped[str] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    media_type: Mapped[str] = mapped_column(String(64))
    extension: Mapped[str] = mapped_column(String(8))


class AnalysisResult(Base):
    __tablename__ = "forensic_analysis_results"
    analysis_id: Mapped[str] = pk()
    investigation_id: Mapped[str] = inv_fk()
    completed_at: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(Json)


class FingerprintMatch(Base):
    __tablename__ = "forensic_fingerprint_matches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[str] = mapped_column(
        ForeignKey("forensic_analysis_results.analysis_id"), index=True)
    fingerprint_id: Mapped[str] = mapped_column(String(128), index=True)
    paper_id: Mapped[str] = mapped_column(String(64))
    centre_id: Mapped[str] = mapped_column(String(64))
    method: Mapped[str] = mapped_column(String(128))
    quality: Mapped[float] = mapped_column(Float)
    authenticated: Mapped[bool | None] = mapped_column(nullable=True)


class BlockchainResult(Base):
    __tablename__ = "forensic_blockchain_results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[str] = mapped_column(
        ForeignKey("forensic_analysis_results.analysis_id"), index=True)
    record_type: Mapped[str] = mapped_column(String(32))
    reference_id: Mapped[str | None] = opt(128)   # includes event_id for security events
    status: Mapped[str] = mapped_column(String(16))
    tx_hash: Mapped[str | None] = opt(80)


class Report(Base):
    __tablename__ = "forensic_reports"
    report_id: Mapped[str] = pk()
    investigation_id: Mapped[str] = inv_fk()
    analysis_id: Mapped[str] = mapped_column(String(36))
    generated_by: Mapped[str] = mapped_column(String(64))
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[str] = mapped_column(String(40))


class Activity(Base):
    __tablename__ = "forensic_activity"
    __table_args__ = (UniqueConstraint("investigation_id", "seq"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    investigation_id: Mapped[str] = inv_fk()
    seq: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String(40))
    actor_id: Mapped[str] = mapped_column(String(64))
    details: Mapped[dict] = mapped_column(Json)
    timestamp: Mapped[str] = mapped_column(String(40))
    prev_hash: Mapped[str] = mapped_column(String(64))
    entry_hash: Mapped[str] = mapped_column(String(64))
