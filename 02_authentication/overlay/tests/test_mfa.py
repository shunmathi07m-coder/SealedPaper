import base64
import time

import pyotp
import pytest
from sqlalchemy import select

from app.modules.auth.models import Credential, RecoveryCode
from app.modules.auth.rbac import RoleName
from tests.auth.conftest import AUTH, PASSWORD, bearer


def code_at(secret, offset=0):
    totp = pyotp.TOTP(secret)
    return totp.generate_otp(int(time.time()) // totp.interval + offset)


@pytest.fixture
def mfa_user(client, signed_in):
    user, _, headers = signed_in("asha")
    enrolled = client.post(f"{AUTH}/mfa/enroll", json={"password": PASSWORD}, headers=headers)
    secret = enrolled.json()["data"]["secret"]
    # confirm with the previous step, leaving the current one free for the test
    confirmed = client.post(f"{AUTH}/mfa/confirm", json={"code": code_at(secret, -1)},
                            headers=headers)
    assert confirmed.status_code == 200, confirmed.text
    return user, headers, secret, confirmed.json()["data"]["recovery_codes"]


def challenge(login):
    data = login("asha").json()["data"]
    assert data["mfa_required"] and data["access_token"] is None and data["refresh_token"] is None
    return data["mfa_token"]


def verify(client, token, **factor):
    return client.post(f"{AUTH}/mfa/verify", json={"mfa_token": token, **factor})


def wrong_code(secret):
    valid = {code_at(secret, i) for i in (-1, 0, 1, 2)}
    return next(c for c in ("000000", "111111", "222222", "333333", "444444") if c not in valid)


def test_enrollment(client, db, signed_in):
    _, _, headers = signed_in("asha")
    bad = client.post(f"{AUTH}/mfa/enroll", json={"password": "wrong-password"}, headers=headers)
    assert bad.status_code == 400
    data = client.post(f"{AUTH}/mfa/enroll", json={"password": PASSWORD},
                       headers=headers).json()["data"]
    assert data["otpauth_uri"].startswith("otpauth://totp/SealedPaper:")
    assert base64.b64decode(data["qr_png_base64"]).startswith(b"\x89PNG")
    stored = db.scalar(select(Credential.mfa_secret_encrypted))
    assert data["secret"] not in stored
    wrong = {"code": wrong_code(data["secret"])}
    assert client.post(f"{AUTH}/mfa/confirm", json=wrong, headers=headers).status_code == 400
    assert not client.get(f"{AUTH}/me", headers=headers).json()["data"]["mfa_enabled"]


def test_totp_login_and_replay(client, login, mfa_user):
    secret = mfa_user[2]
    token = challenge(login)
    assert verify(client, token, code=wrong_code(secret)).status_code == 401
    code = code_at(secret)
    good = verify(client, token, code=code)
    assert good.status_code == 200
    assert client.get(f"{AUTH}/me", headers=bearer(good.json()["data"])).status_code == 200
    assert verify(client, token, code=code_at(secret, 1)).status_code == 401  # token used up
    assert verify(client, challenge(login), code=code).status_code == 401  # code replayed


def test_guessing_locks_the_account(client, login, mfa_user):
    token = challenge(login)
    for _ in range(5):
        assert verify(client, token, code=wrong_code(mfa_user[2])).status_code == 401
    assert verify(client, token, code=code_at(mfa_user[2])).status_code == 401
    assert login("asha").status_code == 401


def test_recovery_codes(client, db, login, mfa_user):
    codes = mfa_user[3]
    assert len(set(codes)) == 10
    stored = set(db.scalars(select(RecoveryCode.code_hash)))
    assert len(stored) == 10 and not stored & {c.replace("-", "") for c in codes}
    assert verify(client, challenge(login), recovery_code=codes[0]).status_code == 200
    assert verify(client, challenge(login), recovery_code=codes[0]).status_code == 401
    assert verify(client, challenge(login), recovery_code=codes[1].upper()).status_code == 200


def test_regenerate_and_disable(client, login, mfa_user):
    _, headers, secret, old = mfa_user
    body = {"password": PASSWORD, "code": code_at(secret)}
    new = client.post(f"{AUTH}/mfa/recovery-codes", json=body, headers=headers)
    assert new.status_code == 200
    assert verify(client, challenge(login), recovery_code=old[0]).status_code == 401
    disable = {"password": PASSWORD, "recovery_code": new.json()["data"]["recovery_codes"][0]}
    assert client.post(f"{AUTH}/mfa/disable", json=disable, headers=headers).status_code == 200
    assert login("asha").json()["data"]["access_token"]


def test_admin_reset(client, login, signed_in, mfa_user):
    _, _, admin = signed_in("root", RoleName.SYSTEM_ADMINISTRATOR)
    url = f"{AUTH}/users/{mfa_user[0].user_id}/mfa/reset"
    assert client.post(url, headers=admin).status_code == 200
    assert client.get(f"{AUTH}/me", headers=mfa_user[1]).status_code == 401
    assert login("asha").json()["data"]["access_token"]
