"""AES-256-GCM via the `cryptography` library. File layout: b"SPE1" | nonce(12) | ciphertext | tag(16)."""
import hashlib
import json
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .errors import IntegrityError_

MAGIC = b"SPE1"
NONCE_LEN = 12
TAG_LEN = 16
KEY_LEN = 32


def new_key() -> bytes:
    return AESGCM.generate_key(bit_length=256)


def new_nonce() -> bytes:
    return secrets.token_bytes(NONCE_LEN)


def aad(context: dict) -> bytes:
    """Canonical additional authenticated data: binds ciphertext to its identifiers."""
    return json.dumps(context, sort_keys=True, separators=(",", ":")).encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encrypt(plaintext: bytes, key: bytes, context: dict) -> tuple[bytes, bytes]:
    """Return (file bytes, nonce). Each key from this module encrypts exactly one file."""
    if len(key) != KEY_LEN:
        raise ValueError("AES-256 requires a 32-byte key")
    nonce = new_nonce()
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, plaintext, aad(context)), nonce


def decrypt(blob: bytes, key: bytes, context: dict) -> bytes:
    if len(key) != KEY_LEN or len(blob) < len(MAGIC) + NONCE_LEN + TAG_LEN or not blob.startswith(MAGIC):
        raise IntegrityError_("Decryption failed")
    nonce, body = blob[4:4 + NONCE_LEN], blob[4 + NONCE_LEN:]
    try:
        return AESGCM(key).decrypt(nonce, body, aad(context))
    except InvalidTag:  # wrong key, modified data or wrong context: deliberately indistinct
        raise IntegrityError_("Decryption failed") from None
