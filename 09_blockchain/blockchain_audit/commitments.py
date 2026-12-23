"""Privacy-preserving references and digests (standard library only)."""
import hashlib
import hmac
import json
import re

_HEX32 = re.compile(r"0x[0-9a-f]{64}")


def bytes32(value: str) -> str:
    """Normalise a 32-byte hex digest; reject anything else, including all zeros."""
    v = value.lower()
    if not v.startswith("0x"):
        v = "0x" + v
    if not _HEX32.fullmatch(v) or v == "0x" + "0" * 64:
        raise ValueError("expected a non-zero 32-byte hex digest")
    return v


def manifest_hash(manifest: dict) -> str:
    """SHA-256 of canonical JSON (sorted keys, no whitespace, UTF-8, no NaN)."""
    data = json.dumps(manifest, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)
    return "0x" + hashlib.sha256(data.encode()).hexdigest()


class Salter:
    """HMAC-SHA256 with a secret pepper, so low-entropy IDs cannot be guessed from the chain.

    Losing or changing the pepper breaks the link between database IDs and chain records.
    """

    def __init__(self, pepper: str):
        if len(pepper) < 32:
            raise ValueError("REFERENCE_PEPPER must be at least 32 characters")
        self._key = pepper.encode()

    def ref(self, domain: str, value) -> str:
        msg = f"sealedpaper:v1:{domain}:{value}".encode()
        return "0x" + hmac.new(self._key, msg, hashlib.sha256).hexdigest()
