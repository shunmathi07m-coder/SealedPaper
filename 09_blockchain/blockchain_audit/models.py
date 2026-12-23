"""SQLAlchemy 2.0 models. Existing SealedPaper IDs are stored as strings (int or UUID)."""
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class BlockchainTransaction(Base):
    __tablename__ = "bc_transactions"
    __table_args__ = (UniqueConstraint("idempotency_key", "attempt"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(160), index=True)
    attempt: Mapped[int]
    args_digest: Mapped[str] = mapped_column(String(66))
    operation: Mapped[str] = mapped_column(String(40))
    chain_id: Mapped[int] = mapped_column(BigInteger)
    contract_address: Mapped[str] = mapped_column(String(42))
    tx_hash: Mapped[str] = mapped_column(String(66), unique=True)
    raw_tx: Mapped[str] = mapped_column(Text)
    sender: Mapped[str] = mapped_column(String(42))
    nonce: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), index=True)
    block_number: Mapped[int | None] = mapped_column(BigInteger)
    block_hash: Mapped[str | None] = mapped_column(String(66))
    block_timestamp: Mapped[int | None] = mapped_column(BigInteger)
    gas_used: Mapped[int | None] = mapped_column(BigInteger)
    error: Mapped[str | None] = mapped_column(String(200))
    rollback: Mapped[dict | None] = mapped_column(JSON)
    paper_id: Mapped[str] = mapped_column(String(64), index=True)
    user_id: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=now)


class TransactionStatusRecord(Base):
    __tablename__ = "bc_transaction_status"
    id: Mapped[int] = mapped_column(primary_key=True)
    transaction_id: Mapped[int] = mapped_column(ForeignKey("bc_transactions.id"), index=True)
    status: Mapped[str] = mapped_column(String(16))
    recorded_at: Mapped[datetime] = mapped_column(default=now)


class _Commitment:
    id: Mapped[int] = mapped_column(primary_key=True)
    ref: Mapped[str] = mapped_column(String(66), unique=True)
    paper_id: Mapped[str] = mapped_column(String(64), index=True)
    paper_ref: Mapped[str] = mapped_column(String(66))
    tx_id: Mapped[int] = mapped_column(ForeignKey("bc_transactions.id"))


class PaperCommitment(_Commitment, Base):
    __tablename__ = "bc_paper_commitments"
    exam_id: Mapped[str] = mapped_column(String(64), index=True)
    generation_id: Mapped[str] = mapped_column(String(64))
    exam_ref: Mapped[str] = mapped_column(String(66))
    generation_ref: Mapped[str] = mapped_column(String(66))
    question_bank_hash: Mapped[str] = mapped_column(String(66))
    blueprint_hash: Mapped[str] = mapped_column(String(66))
    manifest_hash: Mapped[str] = mapped_column(String(66))
    generated_at: Mapped[int] = mapped_column(BigInteger)


class FingerprintCommitment(_Commitment, Base):
    __tablename__ = "bc_fingerprint_commitments"
    fingerprint_id: Mapped[str] = mapped_column(String(64), index=True)
    centre_id: Mapped[str] = mapped_column(String(64))
    fingerprint_hash: Mapped[str] = mapped_column(String(66))
    centre_ref: Mapped[str] = mapped_column(String(66))
    assigned_at: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[int]
    status_tx_id: Mapped[int | None] = mapped_column(ForeignKey("bc_transactions.id"))


class DistributionCommitment(_Commitment, Base):
    __tablename__ = "bc_distribution_commitments"
    distribution_id: Mapped[str] = mapped_column(String(64), index=True)
    centre_id: Mapped[str] = mapped_column(String(64))
    centre_ref: Mapped[str] = mapped_column(String(66))
    event_hash: Mapped[str] = mapped_column(String(66))
    distributed_at: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[int]
    status_tx_id: Mapped[int | None] = mapped_column(ForeignKey("bc_transactions.id"))


class SecurityEventReference(_Commitment, Base):
    __tablename__ = "bc_security_events"
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[int]
    data_hash: Mapped[str] = mapped_column(String(66))
    occurred_at: Mapped[int] = mapped_column(BigInteger)
