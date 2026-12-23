from datetime import timedelta
from uuid import uuid4

import jwt
import pytest
from sqlalchemy import select

from app.models import AuditLog, SecurityEvent
from app.modules.auth import notify
from app.modules.auth.config import get_auth_settings
from app.modules.auth.models import AuthSession, Credential
from app.modules.auth.rbac import RoleName
from app.utils.time import utcnow
from tests.auth.conftest import AUTH, PASSWORD, bearer
from tests.conftest import API

REGISTRATION = {"username": "meena", "email": "meena@example.com", "full_name": "Meena R",
                "password": PASSWORD}


def test_registration_needs_activation(client, db, login, signed_in):
    response = client.post(f"{AUTH}/register", json=REGISTRATION)
    assert response.status_code == 201
    user = response.json()["data"]
    assert user["status"] == "inactive" and PASSWORD not in response.text
    stored = db.scalar(select(Credential.password_hash))
    assert stored.startswith("$argon2id$") and PASSWORD not in stored
    assert login("meena").status_code == 401

    _, _, admin = signed_in("root", RoleName.SYSTEM_ADMINISTRATOR)
    assert client.post(f"{AUTH}/users/{user['user_id']}/activate", headers=admin).status_code == 200
    assert login("meena").status_code == 200


def test_registration_cannot_choose_role_or_duplicate(client):
    escalation = {**REGISTRATION, "role_id": str(uuid4())}
    assert client.post(f"{AUTH}/register", json=escalation).status_code == 422
    assert client.post(f"{AUTH}/register", json=REGISTRATION).status_code == 201
    assert client.post(f"{AUTH}/register", json=REGISTRATION).status_code == 409


@pytest.mark.parametrize("password", ["tiny-pw-7", "aaaaaaaaaaaaaaaa", "my-meena-password"])
def test_weak_passwords_are_refused(client, password):
    response = client.post(f"{AUTH}/register", json={**REGISTRATION, "password": password})
    assert response.status_code in (400, 422) and password not in response.text


def test_login_and_current_user(client, make_user, login):
    make_user("asha")
    for name in ("ASHA", "asha@example.com"):
        data = login(name).json()["data"]
        assert data["access_token"] and data["refresh_token"] and not data["mfa_required"]
    me = client.get(f"{AUTH}/me", headers=bearer(data)).json()["data"]
    assert me["username"] == "asha" and me["role"] == "examination_officer"
    assert "papers.generate" in me["permissions"]


def test_failures_look_identical(make_user, login):
    make_user("asha")
    wrong = login("asha", "wrong-password-123").json()["error"]
    unknown = login("nobody").json()["error"]
    assert wrong == unknown and wrong["code"] == "UNAUTHORIZED"


def test_lockout_and_logging(db, make_user, login):
    make_user("asha")
    for _ in range(5):
        assert login("asha", "wrong-password-123").status_code == 401
    assert login("asha").status_code == 401  # locked even with the right password
    actions = list(db.scalars(select(AuditLog.action)))
    assert actions.count("auth.login.failed") == 6
    assert db.scalar(select(SecurityEvent.event_type)) == "auth.account.locked"


def test_rate_limit(login, monkeypatch):
    monkeypatch.setattr(get_auth_settings(), "auth_rate_limit_per_minute", 2)
    assert [login("x").status_code for _ in range(3)] == [401, 401, 429]


def forged(user_id, session_id, secret=None, **overrides):
    settings = get_auth_settings()
    claims = {"sub": str(user_id), "sid": str(session_id), "typ": "access",
              "iss": settings.jwt_issuer, "aud": settings.jwt_audience,
              "iat": utcnow(), "exp": utcnow() + timedelta(minutes=5), **overrides}
    return jwt.encode(claims, secret or settings.jwt_secret.get_secret_value(), algorithm="HS256")


@pytest.mark.parametrize("kind", ["missing", "garbage", "expired", "signature", "audience",
                                  "type", "unsigned", "session"])
def test_bad_access_tokens(client, db, signed_in, kind):
    user, _, _ = signed_in("asha")
    sid = db.scalar(select(AuthSession.session_id))
    token = {
        "missing": None,
        "garbage": "not.a.jwt",
        "expired": forged(user.user_id, sid, exp=utcnow() - timedelta(seconds=1)),
        "signature": forged(user.user_id, sid, secret="x" * 48),
        "audience": forged(user.user_id, sid, aud="other"),
        "type": forged(user.user_id, sid, typ="refresh"),
        "unsigned": jwt.encode({"sub": str(user.user_id), "sid": str(sid)}, None, algorithm="none"),
        "session": forged(user.user_id, uuid4()),
    }[kind]
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = client.get(f"{AUTH}/me", headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_refresh_rotation_and_reuse(client, db, signed_in):
    _, first, _ = signed_in("asha")
    second = client.post(f"{AUTH}/refresh", json={"refresh_token": first["refresh_token"]})
    assert second.status_code == 200
    second = second.json()["data"]
    assert second["refresh_token"] != first["refresh_token"]
    assert client.get(f"{AUTH}/me", headers=bearer(second)).status_code == 200

    replay = client.post(f"{AUTH}/refresh", json={"refresh_token": first["refresh_token"]})
    assert replay.status_code == 401
    # the whole session is dead, including the newest tokens
    assert client.get(f"{AUTH}/me", headers=bearer(second)).status_code == 401
    newest = {"refresh_token": second["refresh_token"]}
    assert client.post(f"{AUTH}/refresh", json=newest).status_code == 401
    assert db.scalar(select(SecurityEvent.event_type)) == "auth.refresh_token.reuse"


@pytest.mark.parametrize("column", ["expires_at", "idle_expires_at"])
def test_session_expiry(client, db, signed_in, column):
    _, tokens, headers = signed_in("asha")
    setattr(db.scalar(select(AuthSession)), column, utcnow() - timedelta(seconds=1))
    db.commit()
    assert client.get(f"{AUTH}/me", headers=headers).status_code == 401
    body = {"refresh_token": tokens["refresh_token"]}
    assert client.post(f"{AUTH}/refresh", json=body).status_code == 401


def test_logout_revokes_both_tokens(client, signed_in, login):
    _, tokens, headers = signed_in("asha")
    other = bearer(login("asha").json()["data"])
    assert client.post(f"{AUTH}/logout", headers=headers).status_code == 200
    assert client.get(f"{AUTH}/me", headers=headers).status_code == 401
    body = {"refresh_token": tokens["refresh_token"]}
    assert client.post(f"{AUTH}/refresh", json=body).status_code == 401
    assert client.get(f"{AUTH}/me", headers=other).status_code == 200
    client.post(f"{AUTH}/logout-all", headers=other)
    assert client.get(f"{AUTH}/me", headers=other).status_code == 401


def test_list_and_revoke_own_sessions_only(client, signed_in):
    _, _, asha = signed_in("asha")
    _, _, ravi = signed_in("ravi")
    session_id = client.get(f"{AUTH}/sessions", headers=ravi).json()["data"][0]["session_id"]
    assert client.delete(f"{AUTH}/sessions/{session_id}", headers=asha).status_code == 404
    assert client.delete(f"{AUTH}/sessions/{session_id}", headers=ravi).status_code == 200


def test_password_change(client, signed_in, login):
    _, _, headers = signed_in("asha")
    other = bearer(login("asha").json()["data"])
    url = f"{AUTH}/password/change"
    new = "An0ther-Passphrase!"
    wrong = {"current_password": "nope-nope-nope", "new_password": new}
    assert client.post(url, json=wrong, headers=headers).status_code == 400
    right = {"current_password": PASSWORD, "new_password": new}
    assert client.post(url, json=right, headers=headers).status_code == 200
    assert client.get(f"{AUTH}/me", headers=headers).status_code == 200
    assert client.get(f"{AUTH}/me", headers=other).status_code == 401
    assert login("asha").status_code == 401 and login("asha", new).status_code == 200


def test_password_reset(client, signed_in, login, monkeypatch):
    sent = []
    monkeypatch.setattr("app.modules.auth.routes.send_reset_token",
                        lambda email, token: sent.append(token))
    _, _, headers = signed_in("asha")
    known = client.post(f"{AUTH}/password/forgot", json={"email": "asha@example.com"})
    unknown = client.post(f"{AUTH}/password/forgot", json={"email": "no@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json()["data"] == unknown.json()["data"] and len(sent) == 1

    body = {"token": sent[0], "new_password": "Reset-Passphrase-9"}
    assert client.post(f"{AUTH}/password/reset", json=body).status_code == 200
    assert client.post(f"{AUTH}/password/reset", json=body).status_code == 400  # single use
    assert client.get(f"{AUTH}/me", headers=headers).status_code == 401
    assert login("asha", "Reset-Passphrase-9").status_code == 200


def test_console_delivery(monkeypatch, capsys):
    monkeypatch.setattr(get_auth_settings(), "reset_delivery", "console")
    notify.send_reset_token("a@example.com", "TOKEN")
    assert "TOKEN" in capsys.readouterr().out


def test_disabled_account(client, signed_in, login):
    user, tokens, headers = signed_in("asha")
    _, _, admin = signed_in("root", RoleName.SYSTEM_ADMINISTRATOR)
    url = f"{AUTH}/users/{user.user_id}"
    assert client.post(f"{url}/deactivate", headers=admin).status_code == 200
    assert client.get(f"{AUTH}/me", headers=headers).status_code == 401
    assert login("asha").status_code == 401
    body = {"refresh_token": tokens["refresh_token"]}
    assert client.post(f"{AUTH}/refresh", json=body).status_code == 401
    client.post(f"{url}/activate", headers=admin)
    assert client.get(f"{AUTH}/me", headers=headers).status_code == 401  # old session stays dead


def test_status_change_through_core_api_ends_sessions(client, signed_in):
    user, _, headers = signed_in("asha")
    _, _, admin = signed_in("root", RoleName.SYSTEM_ADMINISTRATOR)
    url = f"{API}/users/{user.user_id}"
    assert client.patch(url, json={"status": "suspended"}, headers=admin).status_code == 200
    assert client.patch(url, json={"status": "active"}, headers=admin).status_code == 200
    assert client.get(f"{AUTH}/me", headers=headers).status_code == 401
