"""Key-management abstraction (envelope encryption).

A provider generates a data key and returns it with a wrapped copy. Only the wrapped copy is
stored (in PostgreSQL, never next to the ciphertext). The three methods map onto a cloud KMS's
GenerateDataKey, Decrypt and ReEncrypt, with `context` as the KMS encryption context.
"""
import base64
import binascii
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import Depends

from .config import Settings, get_settings
from .crypto import KEY_LEN, NONCE_LEN, aad, new_key, new_nonce
from .errors import IntegrityError_, KeyUnavailable, Misconfigured


class KeyProvider(Protocol):
    name: str

    def generate_data_key(self, context: dict) -> tuple[bytes, bytes, str]:
        """Return (plaintext key, wrapped key, master key version)."""

    def unwrap(self, wrapped: bytes, master_version: str, context: dict) -> bytes: ...

    def rewrap(self, wrapped: bytes, master_version: str, context: dict) -> tuple[bytes, str]:
        """Re-protect a data key under the active master key."""


class LocalKeyProvider:
    """Development provider: master keys come from the environment."""
    name = "local"

    def __init__(self, master_keys: str, active: str, revoked: str = ""):
        self._keys: dict[str, bytes] = {}
        for entry in filter(None, (e.strip() for e in master_keys.split(","))):
            version, _, encoded = entry.partition(":")
            try:
                key = base64.b64decode(encoded, validate=True)
            except (binascii.Error, ValueError):
                key = b""
            if not version or len(version) > 40 or len(key) != KEY_LEN or version in self._keys:
                raise Misconfigured("Master key configuration is invalid")
            self._keys[version] = key
        self.active = active
        self.revoked = {v.strip() for v in revoked.split(",") if v.strip()}
        if active not in self._keys or active in self.revoked:
            raise Misconfigured("Active master key is missing or revoked")

    def _wrap(self, key: bytes, context: dict) -> bytes:
        nonce = new_nonce()
        bound = aad({**context, "master": self.active})
        return nonce + AESGCM(self._keys[self.active]).encrypt(nonce, key, bound)

    def generate_data_key(self, context):
        key = new_key()
        return key, self._wrap(key, context), self.active

    def unwrap(self, wrapped, master_version, context):
        if master_version in self.revoked or master_version not in self._keys:
            raise KeyUnavailable("The master key for this document is unavailable")
        try:
            return AESGCM(self._keys[master_version]).decrypt(
                wrapped[:NONCE_LEN], wrapped[NONCE_LEN:], aad({**context, "master": master_version}))
        except (InvalidTag, ValueError):
            raise IntegrityError_("Decryption failed") from None

    def rewrap(self, wrapped, master_version, context):
        return self._wrap(self.unwrap(wrapped, master_version, context), context), self.active


def get_key_provider(s: Settings = Depends(get_settings)) -> KeyProvider:
    """FastAPI dependency; override it to plug in an external KMS."""
    return LocalKeyProvider(s.master_keys.get_secret_value(), s.active_master_version,
                            s.revoked_master_versions)
