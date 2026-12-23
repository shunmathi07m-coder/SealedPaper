from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]
Hash = Annotated[str, StringConstraints(pattern=r"^(0x)?[0-9a-fA-F]{64}$")]
Timestamp = Annotated[int, Field(gt=0, lt=2**63)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PaperIn(Strict):
    paper_id: Id
    exam_id: Id
    generation_id: Id
    question_bank_hash: Hash
    blueprint_hash: Hash
    manifest_hash: Hash
    generated_at: Timestamp


class FingerprintIn(Strict):
    paper_id: Id
    fingerprint_id: Id
    centre_id: Id
    fingerprint_hash: Hash
    assigned_at: Timestamp


class DistributionIn(Strict):
    paper_id: Id
    distribution_id: Id
    centre_id: Id
    event_hash: Hash
    distributed_at: Timestamp
    status: Literal["dispatched", "delivered"] = "dispatched"


class DistributionStatusIn(Strict):
    status: Literal["delivered", "failed", "revoked"]


class EventIn(Strict):
    paper_id: Id
    event_id: Id
    kind: Literal["paper_generated", "fingerprint_assigned", "paper_released", "paper_distributed",
                  "access_authorised", "leak_investigated", "verification_completed"]
    data_hash: Hash
    occurred_at: Timestamp


class VerifyPaperIn(Strict):
    paper_id: Id
    manifest_hash: Hash | None = None
