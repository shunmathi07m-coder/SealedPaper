"""Adapter to the existing authentication module.

Replace with:  app.dependency_overrides[get_principal] = your_dependency
"""
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings, get_settings

ENCRYPT = "paper:encrypt"
READ = "encryption:read"
CONFIGURE = "release:configure"
REQUEST = "release:request"
APPROVE = "release:approve"
MANUAL = "release:manual"
ACCESS = "paper:access"
REVOKE = "access:revoke"
ROTATE = "key:rotate"
AUDIT = "audit:read"
ALL_PERMISSIONS = frozenset({ENCRYPT, READ, CONFIGURE, REQUEST, APPROVE, MANUAL, ACCESS, REVOKE,
                             ROTATE, AUDIT})


@dataclass(frozen=True)
class Principal:
    user_id: str
    role_id: str
    institution_id: str
    permissions: frozenset[str]
    centre_id: str | None = None


_bearer = HTTPBearer(auto_error=False)


def get_principal(cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
                  s: Settings = Depends(get_settings)) -> Principal:
    denied = HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    secret = s.jwt_secret.get_secret_value()
    if cred is None or len(secret) < 32:
        raise denied
    try:
        c = jwt.decode(cred.credentials, secret, algorithms=["HS256"], audience=s.jwt_audience,
                       issuer=s.jwt_issuer, options={"require": ["exp", "sub", "aud", "iss"]})
        text = [c["sub"], c["role_id"], c["institution_id"]]
        centre = c.get("centre_id")
        if not all(isinstance(v, str) and 0 < len(v) <= 100 for v in text + ([centre] if centre is not None else [])):
            raise ValueError
        if not isinstance(c["permissions"], list):
            raise ValueError
        return Principal(*text, frozenset(c["permissions"]), centre)
    except (jwt.PyJWTError, KeyError, ValueError, TypeError):
        raise denied from None
