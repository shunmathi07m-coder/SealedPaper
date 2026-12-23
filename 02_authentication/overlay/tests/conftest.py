import pytest
from sqlalchemy import select

from app.models import Role, User
from app.modules.auth import ratelimit, service
from app.modules.auth.rbac import RoleName, seed_rbac
from tests.conftest import API

AUTH = f"{API}/auth"
PASSWORD = "Str0ng-Passphrase!"


@pytest.fixture(autouse=True)
def seeded(clean_tables):
    from app.db.session import get_session_factory

    ratelimit.reset()
    with get_session_factory()() as db:
        seed_rbac(db)


@pytest.fixture
def make_user(db):
    """Create an active account directly in the database."""

    def _make(username, role=RoleName.EXAMINATION_OFFICER, centre_id=None):
        role_id = db.scalar(select(Role.role_id).where(Role.name == role.value))
        user = User(username=username, email=f"{username}@example.com", full_name=username,
                    role_id=role_id, centre_id=centre_id)
        db.add(user)
        db.flush()
        service.set_password(db, user, PASSWORD)
        db.commit()
        return user

    return _make


@pytest.fixture
def login(client):
    def _login(username, password=PASSWORD):
        return client.post(f"{AUTH}/login", json={"username": username, "password": password})

    return _login


def bearer(tokens: dict) -> dict:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest.fixture
def signed_in(make_user, login):
    """signed_in(name, role) -> (user, tokens, headers)"""

    def _signed_in(username, role=RoleName.EXAMINATION_OFFICER, **options):
        user = make_user(username, role, **options)
        tokens = login(username).json()["data"]
        return user, tokens, bearer(tokens)

    return _signed_in
