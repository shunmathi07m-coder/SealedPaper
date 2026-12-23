"""Seeds and the deterministic cryptographically secure generator built on them."""
import hashlib
import hmac
import secrets
from typing import Protocol

from app.qbank.errors import QBankError


class SeedProvider(Protocol):
    """Implemented later by the verifiable-randomness module."""

    def get_seed(self, seed_reference: str) -> bytes: ...


def get_seed_provider() -> SeedProvider | None:
    """Override with app.dependency_overrides to plug in a provider."""
    return None


def new_seed() -> bytes:
    return secrets.token_bytes(32)


def parse_seed(value: str) -> bytes:
    try:
        seed = bytes.fromhex(value)
    except ValueError:
        raise QBankError(422, "invalid_seed", "seed must be hexadecimal") from None
    return check_seed(seed)


def check_seed(seed: bytes) -> bytes:
    if not 32 <= len(seed) <= 128:
        raise QBankError(422, "invalid_seed", "seed must be 32 to 128 bytes")
    return seed


def seed_digest(seed: bytes) -> str:
    return hashlib.sha256(b"sealedpaper/seed\x00" + seed).hexdigest()


class SeededRandom:
    """HMAC-SHA256 in counter mode. Same seed and context give the same stream."""

    def __init__(self, seed: bytes, context: str):
        self._key, self._context = seed, context.encode()
        self._counter, self._buffer = 0, b""

    def _bytes(self, n: int) -> bytes:
        while len(self._buffer) < n:
            block = self._context + b"\x00" + self._counter.to_bytes(8, "big")
            self._buffer += hmac.new(self._key, block, hashlib.sha256).digest()
            self._counter += 1
        out, self._buffer = self._buffer[:n], self._buffer[n:]
        return out

    def below(self, n: int) -> int:
        """Uniform integer in [0, n) by rejection sampling (no modulo bias)."""
        limit = (1 << 64) - ((1 << 64) % n)
        while True:
            value = int.from_bytes(self._bytes(8), "big")
            if value < limit:
                return value % n

    def shuffle(self, items: list) -> None:
        for i in range(len(items) - 1, 0, -1):
            j = self.below(i + 1)
            items[i], items[j] = items[j], items[i]
