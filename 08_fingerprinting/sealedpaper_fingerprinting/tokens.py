"""Random identifiers and HMAC-SHA256 authenticated tokens (standard primitives only)."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets

VERSION = 1
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32
TOKEN_RE = re.compile(r"SPFP1\.([0-9a-f]{16})\.([0-9a-f]{32})")
TRACKING_RE = re.compile(r"SP-[0-9A-HJKMNP-TV-Z]{5}-[0-9A-HJKMNP-TV-Z]{5}")


def new_fingerprint_code() -> str:
    """64 random bits. Deliberately not derived from any centre or paper ID."""
    return secrets.token_hex(8)


def new_tracking_code() -> str:
    part = lambda: "".join(secrets.choice(_ALPHABET) for _ in range(5))
    return f"SP-{part()}-{part()}"


def _mac(secret: bytes, code: str) -> str:
    return hmac.new(secret, f"token|v1|{code}".encode(), hashlib.sha256).hexdigest()[:32]


def make_token(secret: bytes, code: str) -> str:
    return f"SPFP1.{code}.{_mac(secret, code)}"


def parse_tokens(secret: bytes, text: str) -> tuple[set[str], int]:
    """Return (codes with a valid MAC, number of tokens with an invalid MAC)."""
    valid, invalid = set(), 0
    for code, mac in TOKEN_RE.findall(text or ""):
        if hmac.compare_digest(mac, _mac(secret, code)):
            valid.add(code)
        else:
            invalid += 1
    return valid, invalid


def pattern_bytes(secret: bytes, code: str, n: int) -> bytes:
    """Keyed, reproducible byte stream: HMAC-SHA256 seed expanded with SHAKE-256."""
    seed = hmac.new(secret, f"raster|v1|{code}".encode(), hashlib.sha256).digest()
    return hashlib.shake_256(seed).digest(n)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
