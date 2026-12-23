from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

HostID = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.:\-]+$")]
OptionalHostID = Annotated[str, StringConstraints(max_length=64, pattern=r"^[A-Za-z0-9_.:\-]*$")]


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paper_id: HostID
    exam_id: HostID
    centre_id: HostID
    distribution_id: OptionalHostID = ""
    generation_id: OptionalHostID = ""


class FingerprintOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    fingerprint_id: str
    paper_id: str
    exam_id: str
    centre_id: str
    distribution_id: str
    fingerprint_code: str
    tracking_code: str
    fingerprint_method: str
    fingerprint_version: int
    creation_timestamp: datetime
    verification_status: str


class CompareIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: str = Field(min_length=1, max_length=80)
