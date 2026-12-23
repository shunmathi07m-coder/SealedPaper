"""Integration seam for SealedPaper's existing authentication.

The host overrides `get_principal`:  app.dependency_overrides[get_principal] = my_adapter
Without an override every request is rejected, except opt-in development tokens on chain 31337.
"""
import json
import os
import secrets
from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException

ROLE_PERMISSIONS = {
    "admin": {"paper", "fingerprint", "distribution", "event", "read", "verify"},
    "exam_controller": {"paper", "fingerprint", "event", "read", "verify"},
    "distribution_officer": {"distribution", "read"},
    "security_officer": {"event", "read", "verify"},
    "auditor": {"read", "verify"},
}


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: frozenset


def get_principal(authorization: str = Header(default="")) -> Principal:
    raw = os.environ.get("AUDIT_DEV_TOKENS")  # {"token": {"user_id": "1", "roles": ["admin"]}}
    if raw and os.environ.get("CHAIN_ID", "31337") == "31337":
        token = authorization.removeprefix("Bearer ").strip()
        for known, who in json.loads(raw).items():
            if secrets.compare_digest(known.encode(), token.encode()):
                return Principal(str(who["user_id"]), frozenset(who["roles"]))
    raise HTTPException(401, "not authenticated")


def require(permission: str):
    def check(principal: Principal = Depends(get_principal)) -> Principal:
        if not any(permission in ROLE_PERMISSIONS.get(r, ()) for r in principal.roles):
            raise HTTPException(403, "insufficient role")
        return principal
    return check
