import datetime as dt
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

Identifier = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,99}$")]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceDocument(Strict):
    """Metadata from the PDF module (Account 6)."""
    document_id: Identifier
    paper_id: Identifier
    exam_id: Identifier
    generation_id: Identifier
    document_hash: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class ReleaseConfig(Strict):
    mode: Literal["scheduled", "manual"]
    release_time: AwareDatetime | None = None  # manual mode: optional "not before"
    expiry_time: AwareDatetime
    centre_ids: list[Identifier] = Field(min_length=1, max_length=2000)
    required_approvals: int | None = Field(None, ge=1, le=20)

    @model_validator(mode="after")
    def check(self):
        if self.mode == "scheduled" and self.release_time is None:
            raise ValueError("scheduled release needs release_time")
        if self.release_time and self.expiry_time <= self.release_time:
            raise ValueError("expiry_time must be after release_time")
        if len(set(self.centre_ids)) != len(self.centre_ids):
            raise ValueError("centre_ids must be unique")
        return self


class ApprovalRequest(Strict):
    policy_version: int = Field(ge=1)  # must match what the requester reviewed


class Decision(ApprovalRequest):
    approve: bool
    comment: Annotated[str, StringConstraints(max_length=500)] | None = None


class Revocation(Strict):
    scope: Literal["paper", "centre", "user", "key"]
    target: Identifier | None = None
    reason: Reason

    @model_validator(mode="after")
    def check(self):
        if (self.scope in ("centre", "user")) != (self.target is not None):
            raise ValueError("target is required for centre/user scope only")
        return self


class Rotation(Strict):
    mode: Literal["rewrap", "reencrypt"] = "rewrap"


class Model(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class EncryptionMetadata(Model):
    encryption_id: str
    document_id: str
    paper_id: str
    exam_id: str
    generation_id: str
    key_id: str
    key_version: int
    key_status: str
    algorithm: str = "AES-256-GCM"
    plaintext_hash: str
    ciphertext_hash: str
    size_bytes: int
    created_by: str
    created_at: dt.datetime


class ApprovalOut(Model):
    policy_version: int
    user_id: str
    role_id: str
    approved: bool
    comment: str | None
    decided_at: dt.datetime


class ReleaseStatus(Model):
    encryption_id: str
    paper_id: str
    exam_id: str
    generation_id: str
    key_id: str
    status: str  # unconfigured|draft|pending|approved|released|rejected|revoked|expired
    policy_version: int | None = None
    mode: str | None = None
    release_time: dt.datetime | None = None
    expiry_time: dt.datetime | None = None
    centre_ids: list[str] = []
    required_approvals: int | None = None
    approvals_received: int = 0
    history: list[ApprovalOut] = []


class Grant(Model):
    grant_id: str
    encryption_id: str
    centre_id: str
    expires_at: dt.datetime


class AuditOut(Model):
    id: int
    timestamp: dt.datetime
    user_id: str
    role_id: str
    centre_id: str | None
    encryption_id: str | None
    action: str
    outcome: str
    detail: str | None


class RotationOut(Model):
    mode: str
    from_version: int
    to_version: int
    from_master: str
    to_master: str
    rotated_by: str
    rotated_at: dt.datetime


class AuditHistory(Model):
    events: list[AuditOut]
    rotations: list[RotationOut]
