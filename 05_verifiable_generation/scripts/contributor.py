"""Runs on the independent contributor's own machine.

  python scripts/contributor.py commit SESSION_ID USER_ID entropy.secret
Prints the body for POST .../contributions and saves the entropy for the reveal.
The private key is read from CONTRIBUTOR_PRIVATE_KEY.
"""
import json
import os
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, ".")
from sealedpaper_vg import crypto  # noqa: E402

if len(sys.argv) != 5 or sys.argv[1] != "commit":
    sys.exit(__doc__)
_, _, session_id, user_id, path = sys.argv
key = Ed25519PrivateKey.from_private_bytes(bytes.fromhex(os.environ["CONTRIBUTOR_PRIVATE_KEY"]))
entropy = crypto.new_secret()
# O_EXCL: never overwrite entropy that may still be needed; 0600: owner only.
with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as fh:
    fh.write(entropy.hex())
commitment = crypto.contributor_commitment(session_id, user_id, entropy)
signature = key.sign(crypto.contribution_message(session_id, user_id, commitment)).hex()
print(json.dumps({"commitment": commitment, "signature": signature}))
