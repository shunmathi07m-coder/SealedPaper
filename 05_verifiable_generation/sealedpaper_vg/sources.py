"""Randomness source descriptions and the adapter for independent sources."""
from dataclasses import dataclass
from typing import Protocol

from .errors import Unavailable

LOCAL_SOURCE = {
    "source_id": "local-os-csprng",
    "description": "Server secret from Python `secrets` (operating-system CSPRNG)",
    "is_independent_public_vrf": False,
    "limitations": [
        "Not a public VRF: no third party can prove how the server secret was produced.",
        "The server operator knows all inputs after reveal and can predict the paper before release.",
        "A participant can abort by withholding a reveal; aborts are recorded, not prevented.",
        "Collusion between the server operator and the contributor defeats the independence claim.",
    ],
}


@dataclass(frozen=True)
class ExternalRandomness:
    value: bytes
    proof: str  # hex or opaque string, checked by the source's verify()


class IndependentRandomnessSource(Protocol):
    """Implement for a blockchain VRF, drand-style beacon, HSM, etc.

    `fetch` must be bound to `request_id` (the session context hash, fixed
    before the output exists) and must return the SAME result when called again.
    `verify` must work with public data only.
    """
    source_id: str
    is_independent_public_vrf: bool
    limitations: list[str]

    def fetch(self, request_id: str) -> ExternalRandomness: ...

    def verify(self, request_id: str, value: bytes, proof: str) -> bool: ...


class UnconfiguredVRFSource:
    """Placeholder that fails closed. It never substitutes local randomness."""
    source_id = "external-vrf-unconfigured"
    is_independent_public_vrf = False
    limitations = ["No external VRF credentials configured."]

    def fetch(self, request_id: str) -> ExternalRandomness:
        raise Unavailable("external VRF is not configured", "vrf_not_configured")

    def verify(self, request_id: str, value: bytes, proof: str) -> bool:
        return False


def describe(source: IndependentRandomnessSource | None) -> dict:
    if source is None:
        return {**LOCAL_SOURCE, "external": None}
    return {**LOCAL_SOURCE, "external": {
        "source_id": source.source_id,
        "is_independent_public_vrf": source.is_independent_public_vrf,
        "limitations": list(source.limitations)}}
