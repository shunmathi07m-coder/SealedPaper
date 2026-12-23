import json
import os
from dataclasses import dataclass, field

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


@dataclass(frozen=True)
class Settings:
    master_key: bytes = field(repr=False)
    signing_key: Ed25519PrivateKey = field(repr=False)
    contributor_keys: dict[str, str]
    commit_timeout_seconds: int = 3600
    reveal_timeout_seconds: int = 3600
    max_failed_sessions_per_paper: int = 3

    @classmethod
    def from_env(cls) -> "Settings":
        """Fails closed: there are no default keys."""
        def required(name: str) -> str:
            value = os.environ.get(name)
            if not value:
                raise RuntimeError(f"environment variable {name} is required")
            return value

        master = bytes.fromhex(required("SEALEDPAPER_MASTER_KEY"))
        signing = bytes.fromhex(required("SEALEDPAPER_SIGNING_KEY"))
        if len(master) != 32 or len(signing) != 32:
            raise RuntimeError("master and signing keys must each be 32 bytes (64 hex characters)")
        values = {
            "commit_timeout_seconds": int(os.environ.get("VG_COMMIT_TIMEOUT_SECONDS", "3600")),
            "reveal_timeout_seconds": int(os.environ.get("VG_REVEAL_TIMEOUT_SECONDS", "3600")),
            "max_failed_sessions_per_paper": int(os.environ.get("VG_MAX_FAILED_SESSIONS", "3")),
        }
        if min(values.values()) < 1:
            raise RuntimeError("timeouts and limits must be positive")
        return cls(master, Ed25519PrivateKey.from_private_bytes(signing),
                   json.loads(required("SEALEDPAPER_CONTRIBUTOR_KEYS")), **values)
