"""Thin wrappers over established primitives (hashlib, secrets, `cryptography`).

No custom cryptographic primitive is defined here: SHA-256, HKDF-SHA256,
HMAC-SHA256, AES-256-GCM and Ed25519 only.
"""
import secrets

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .canonical import canonical_bytes, hash_json, sha256_hex

DOMAIN = "sealedpaper/vg/v1"


def new_secret() -> bytes:
    return secrets.token_bytes(32)


def server_commitment(context_hash: str, secret: bytes) -> str:
    return hash_json({"domain": f"{DOMAIN}/server-commitment", "context_hash": context_hash,
                      "secret": secret.hex()})


def contributor_commitment(session_id: str, contributor_id: str, entropy: bytes) -> str:
    return hash_json({"domain": f"{DOMAIN}/contributor-commitment", "session_id": session_id,
                      "contributor_id": contributor_id, "entropy": entropy.hex()})


def fingerprint(value: bytes) -> str:
    """Session-independent digest used only to detect reused randomness."""
    return sha256_hex(f"{DOMAIN}/fingerprint|".encode() + value)


def contribution_message(session_id: str, contributor_id: str, commitment: str) -> bytes:
    return canonical_bytes({"domain": f"{DOMAIN}/contribution-signature", "session_id": session_id,
                            "contributor_id": contributor_id, "commitment": commitment})


def derive_seed(*, context_hash: str, generation_id: str, server_secret: bytes,
                contributor_entropy: bytes, external_entropy: bytes | None) -> bytes:
    """HKDF-SHA256. Canonical JSON framing of the inputs prevents concatenation ambiguity."""
    ikm = canonical_bytes({
        "server": server_secret.hex(),
        "contributor": contributor_entropy.hex(),
        "external": external_entropy.hex() if external_entropy is not None else None,
    })
    info = canonical_bytes({"domain": f"{DOMAIN}/generation-seed", "generation_id": generation_id})
    return HKDF(algorithm=hashes.SHA256(), length=32,
                salt=bytes.fromhex(context_hash), info=info).derive(ikm)


def seed_commitment(generation_id: str, seed: bytes) -> str:
    return hash_json({"domain": f"{DOMAIN}/seed-commitment", "generation_id": generation_id,
                      "seed": seed.hex()})


def encrypt(key: bytes, plaintext: bytes, aad: str) -> bytes:
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad.encode())


def decrypt(key: bytes, blob: bytes, aad: str) -> bytes:
    return AESGCM(key).decrypt(blob[:12], blob[12:], aad.encode())


def public_key_hex(private_key: Ed25519PrivateKey) -> str:
    return private_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def verify_signature(public_hex: str, signature_hex: str, message: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_hex)).verify(
            bytes.fromhex(signature_hex), message)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False
