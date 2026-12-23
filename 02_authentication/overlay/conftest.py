"""Project-level test setup added by the authentication module.

The backend's own tests (tests/*.py) exercise CRUD without logging in, so for those files
the module is not plugged into the guards. Tests in tests/auth run with it fully enforced.
"""

import os
import secrets
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

os.environ.update(
    JWT_SECRET=secrets.token_urlsafe(48),
    MFA_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    AUTH_RATE_LIMIT_PER_MINUTE="1000",
    ALLOW_SELF_REGISTRATION="true",
    RESET_DELIVERY="none",
    WS_RECHECK_SECONDS="0.1",
)


@pytest.fixture(autouse=True)
def _unguarded_foundation_tests(request, monkeypatch):
    if "auth" not in Path(str(request.node.path)).parts[-2:]:
        import app.modules.auth

        monkeypatch.setattr(app.modules.auth, "setup", lambda application: None)
