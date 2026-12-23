"""Tables owned by this module. Host identifiers are stored as strings, without foreign keys."""
import datetime as dt

from sqlalchemy import (JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Integer, LargeBinary,
                        String, Text, UniqueConstraint)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

TS = DateTime(timezone=True)


class Base(DeclarativeBase):
    pass


def _enc_fk():
    return mapped_column(ForeignKey("enc_records.encryption_id"), index=True)


class EncryptionRecord(Base):
    __tablename__ = "enc_records"
    __table_args__ = (UniqueConstraint("institution_id", "document_id", name="uq_enc_document"),)

    encryption_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    institution_id: Mapped[str] = mapped_column(String(100))
    document_id: Mapped[str] = mapped_column(String(100))
    paper_id: Mapped[str] = mapped_column(String(100), index=True)
    exam_id: Mapped[str] = mapped_column(String(100))
    generation_id: Mapped[str] = mapped_column(String(100))
    key_id: Mapped[str] = mapped_column(String(36), unique=True)
    key_version: Mapped[int] = mapped_column(Integer)
    nonce: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    plaintext_hash: Mapped[str] = mapped_column(String(64))
    ciphertext_hash: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    storage_name: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[dt.datetime] = mapped_column(TS)


class KeyMetadata(Base):
    __tablename__ = "enc_keys"
    __table_args__ = (CheckConstraint("status in ('active','retired','revoked')", name="ck_enc_key_status"),)

    key_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    key_version: Mapped[int] = mapped_column(Integer, primary_key=True)
    encryption_id: Mapped[str] = _enc_fk()
    provider: Mapped[str] = mapped_column(String(40))
    master_version: Mapped[str] = mapped_column(String(40))
    wrapped_key: Mapped[bytes] = mapped_column(LargeBinary)
    status: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[dt.datetime] = mapped_column(TS)


class ReleasePolicy(Base):
    __tablename__ = "enc_release_policies"

    encryption_id: Mapped[str] = mapped_column(ForeignKey("enc_records.encryption_id"), primary_key=True)
    policy_version: Mapped[int] = mapped_column(Integer)
    mode: Mapped[str] = mapped_column(String(10))  # scheduled | manual
    release_time: Mapped[dt.datetime | None] = mapped_column(TS)
    expiry_time: Mapped[dt.datetime] = mapped_column(TS)
    centre_ids: Mapped[list] = mapped_column(JSON)
    required_approvals: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(12))  # draft|pending|approved|rejected|revoked
    requested_by: Mapped[str | None] = mapped_column(String(100))
    released_at: Mapped[dt.datetime | None] = mapped_column(TS)  # manual mode only
    updated_at: Mapped[dt.datetime] = mapped_column(TS)


class ReleaseApproval(Base):
    __tablename__ = "enc_release_approvals"
    __table_args__ = (UniqueConstraint("encryption_id", "policy_version", "user_id",
                                       name="uq_enc_one_decision_per_user"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    encryption_id: Mapped[str] = _enc_fk()
    policy_version: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[str] = mapped_column(String(100))
    role_id: Mapped[str] = mapped_column(String(100))
    approved: Mapped[bool] = mapped_column(Boolean)
    comment: Mapped[str | None] = mapped_column(String(500))
    decided_at: Mapped[dt.datetime] = mapped_column(TS)


class AccessRequest(Base):
    __tablename__ = "enc_access_requests"

    grant_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    encryption_id: Mapped[str] = _enc_fk()
    policy_version: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[str] = mapped_column(String(100))
    centre_id: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[dt.datetime] = mapped_column(TS)
    expires_at: Mapped[dt.datetime] = mapped_column(TS)
    used_at: Mapped[dt.datetime | None] = mapped_column(TS)


class AccessRevocation(Base):
    __tablename__ = "enc_access_revocations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    encryption_id: Mapped[str] = _enc_fk()
    scope: Mapped[str] = mapped_column(String(10))  # paper | centre | user
    target: Mapped[str | None] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(String(500))
    revoked_by: Mapped[str] = mapped_column(String(100))
    revoked_at: Mapped[dt.datetime] = mapped_column(TS)


class KeyRotation(Base):
    __tablename__ = "enc_key_rotations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    encryption_id: Mapped[str] = _enc_fk()
    key_id: Mapped[str] = mapped_column(String(36))
    mode: Mapped[str] = mapped_column(String(10))  # rewrap | reencrypt
    from_version: Mapped[int] = mapped_column(Integer)
    to_version: Mapped[int] = mapped_column(Integer)
    from_master: Mapped[str] = mapped_column(String(40))
    to_master: Mapped[str] = mapped_column(String(40))
    rotated_by: Mapped[str] = mapped_column(String(100))
    rotated_at: Mapped[dt.datetime] = mapped_column(TS)


class AuditEvent(Base):
    __tablename__ = "enc_audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    timestamp: Mapped[dt.datetime] = mapped_column(TS)
    institution_id: Mapped[str] = mapped_column(String(100), index=True)
    user_id: Mapped[str] = mapped_column(String(100))
    role_id: Mapped[str] = mapped_column(String(100))
    centre_id: Mapped[str | None] = mapped_column(String(100))
    encryption_id: Mapped[str | None] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(40))
    outcome: Mapped[str] = mapped_column(String(10))  # success | denied | failed
    detail: Mapped[str | None] = mapped_column(Text)
