from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

Identifier = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._:-]+$")]
Hex64 = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Signature = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{128}$")]
Entropy = Annotated[str, StringConstraints(pattern=r"^(?:[0-9a-f]{2}){32,64}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BankCommitIn(Strict):
    question_bank_id: Identifier
    version: Identifier


class BlueprintCommitIn(Strict):
    blueprint_id: Identifier
    version: Identifier


class SessionIn(Strict):
    exam_id: Identifier
    paper_id: Identifier
    generation_id: Identifier
    bank_commitment_id: Identifier
    blueprint_commitment_id: Identifier
    release_not_before: AwareDatetime


class ContributionIn(Strict):
    commitment: Hex64
    signature: Signature


class RevealIn(Strict):
    entropy: Entropy


class VerifyIn(Strict):
    expected_manifest_hash: Hex64 | None = None
