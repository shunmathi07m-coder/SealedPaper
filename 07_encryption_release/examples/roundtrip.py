"""Encrypt and decrypt a real PDF without a database. The key exists only while this runs.

usage: python examples/roundtrip.py [input.pdf] [output.spe]
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sealedpaper_secure import crypto
from sealedpaper_secure.errors import IntegrityError_

source = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "samples" / "sample_input.pdf"
target = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "samples" / "sample_paper.spe"

pdf = source.read_bytes()
key = crypto.new_key()
context = {"paper_id": "PAPER-CS401-001", "plaintext_hash": crypto.sha256(pdf)}
blob, nonce = crypto.encrypt(pdf, key, context)
target.write_bytes(blob)
target.with_suffix(".json").write_text(json.dumps(
    {"algorithm": "AES-256-GCM", "nonce_hex": nonce.hex(), "context": context,
     "ciphertext_sha256": crypto.sha256(blob),
     "note": "No key is stored. This sample cannot be decrypted after the script exits."}, indent=2))
assert crypto.decrypt(target.read_bytes(), key, context) == pdf
print("encrypted and decrypted:", len(pdf), "bytes, hash verified")

for label, bad_blob, bad_key in (("modified file", blob[:-1] + bytes([blob[-1] ^ 1]), key),
                                 ("wrong key", blob, crypto.new_key())):
    try:
        crypto.decrypt(bad_blob, bad_key, context)
        raise SystemExit(f"FAILED: {label} was accepted")
    except IntegrityError_:
        print("rejected:", label)
