"""Print fresh keys. Store them in a secrets manager; never commit them."""
import secrets
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, ".")
from sealedpaper_vg import crypto  # noqa: E402

print("# server")
print(f"SEALEDPAPER_MASTER_KEY={secrets.token_hex(32)}")
print(f"SEALEDPAPER_SIGNING_KEY={secrets.token_hex(32)}")
seed = secrets.token_bytes(32)
print("# contributor: the private key stays with the contributor, NOT on the server")
print(f"CONTRIBUTOR_PRIVATE_KEY={seed.hex()}")
print(f"CONTRIBUTOR_PUBLIC_KEY={crypto.public_key_hex(Ed25519PrivateKey.from_private_bytes(seed))}")
