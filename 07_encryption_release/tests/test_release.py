import threading
import time

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from sealedpaper_secure import auth, crypto
from sealedpaper_secure.api import get_clock
from sealedpaper_secure.config import get_settings
from sealedpaper_secure.db import get_session
from sealedpaper_secure.errors import Conflict, Forbidden, InvalidInput, NotFound
from sealedpaper_secure.main import app
from sealedpaper_secure.schemas import Decision, Revocation
from sealedpaper_secure.service import SecureService

from conftest import HOUR, config, provider


def yes(version):
    return Decision(policy_version=version, approve=True)


def test_premature_access_then_scheduled_release(service, user, clock, approved, pdf):
    eid = approved()
    officer = user("officer")
    with pytest.raises(Forbidden, match="approved"):
        service.authorise(officer, eid)
    clock.now += HOUR
    assert service.status(user(), eid).status == "released"
    grant = service.authorise(officer, eid)
    assert service.download(officer, grant.grant_id) == ("PAPER-1", pdf)
    with pytest.raises(Forbidden, match="already been used"):
        service.download(officer, grant.grant_id)


def test_time_alone_does_not_release(service, user, clock, encrypted):
    eid = encrypted.encryption_id
    with pytest.raises(Forbidden, match="unconfigured"):
        service.authorise(user(), eid)
    service.configure(user(), eid, config())
    clock.now += 2 * HOUR
    with pytest.raises(Forbidden, match="draft"):
        service.authorise(user(), eid)


def test_multi_approver_threshold_and_duplicates(service, user, encrypted):
    eid = encrypted.encryption_id
    v = service.configure(user(), eid, config(required_approvals=3)).policy_version
    with pytest.raises(Conflict):
        service.decide(user("a1"), eid, yes(v))  # not yet requested
    service.request_approval(user("requester"), eid, v)
    assert service.decide(user("a1"), eid, yes(v)).status == "pending"
    with pytest.raises(Conflict, match="already"):
        service.decide(user("a1"), eid, yes(v))
    for excluded in ("requester", "encryptor"):
        with pytest.raises(Forbidden):
            service.decide(user(excluded), eid, yes(v))
    with pytest.raises(Forbidden):
        service.decide(user("a9", permissions={auth.READ}), eid, yes(v))
    assert service.decide(user("a2"), eid, yes(v)).approvals_received == 2
    result = service.decide(user("a3"), eid, yes(v))
    assert result.status == "approved" and [a.user_id for a in result.history] == ["a1", "a2", "a3"]


def test_one_rejection_blocks(service, user, encrypted):
    eid = encrypted.encryption_id
    v = service.configure(user(), eid, config()).policy_version
    service.request_approval(user("requester"), eid, v)
    assert service.decide(user("a1"), eid, Decision(policy_version=v, approve=False)).status == "rejected"
    with pytest.raises(Conflict):
        service.decide(user("a2"), eid, yes(v))


def test_policy_change_discards_approvals(service, user, approved):
    eid = approved()
    changed = service.configure(user(), eid, config(centre_ids=["C9"]))
    assert changed.status == "draft" and changed.approvals_received == 0 and len(changed.history) == 2
    with pytest.raises(Conflict, match="changed"):
        service.decide(user("a3"), eid, yes(changed.policy_version - 1))


def test_threshold_has_a_floor(service, user, encrypted):
    with pytest.raises(InvalidInput):
        service.configure(user(), encrypted.encryption_id, config(required_approvals=1))


def test_manual_release(service, user, clock, approved):
    eid = approved(mode="manual")
    with pytest.raises(Conflict, match="earliest"):
        service.manual_release(user(), eid)
    clock.now += HOUR
    with pytest.raises(Forbidden):
        service.authorise(user(), eid)
    with pytest.raises(Forbidden):
        service.manual_release(user(permissions={auth.ACCESS}), eid)
    assert service.manual_release(user(), eid).status == "released"
    assert service.authorise(user(), eid)


def test_manual_release_needs_approval(service, user, encrypted):
    service.configure(user(), encrypted.encryption_id, config(mode="manual", release_time=None))
    with pytest.raises(Conflict):
        service.manual_release(user(), encrypted.encryption_id)


def test_centre_and_institution_restrictions(service, user, clock, approved):
    eid = approved()
    clock.now += 2 * HOUR
    for centre in ("C3", None):
        with pytest.raises(Forbidden, match="centre"):
            service.authorise(user("x", centre=centre), eid)
    with pytest.raises(NotFound):
        service.authorise(user("x", inst="OTHER"), eid)
    grant = service.authorise(user("officer"), eid)
    for thief in (user("someone-else"), user("officer", centre="C2")):
        with pytest.raises(NotFound):
            service.download(thief, grant.grant_id)


def test_expiry_and_grant_lifetime(service, user, clock, approved):
    eid = approved()
    clock.now += 2 * HOUR
    stale = service.authorise(user(), eid)
    clock.now += HOUR / 6
    with pytest.raises(Forbidden, match="grant has expired"):
        service.download(user(), stale.grant_id)
    clock.now += 3 * HOUR
    assert service.status(user(), eid).status == "expired"
    with pytest.raises(Forbidden):
        service.authorise(user(), eid)


@pytest.mark.parametrize("scope,target", [("paper", None), ("centre", "C1"), ("user", "officer")])
def test_revocation_applies_to_existing_grants(service, user, clock, approved, scope, target):
    eid = approved()
    clock.now += 2 * HOUR
    grant = service.authorise(user("officer"), eid)
    service.revoke(user(), eid, Revocation(scope=scope, target=target, reason="leak reported"))
    with pytest.raises(Forbidden):
        service.download(user("officer"), grant.grant_id)
    with pytest.raises(Forbidden):
        service.authorise(user("officer"), eid)


def test_concurrent_use_of_one_grant(engine, settings, clock, service, user, approved):
    eid = approved()
    clock.now += 2 * HOUR
    grant = service.authorise(user(), eid)
    results, gate = [], threading.Barrier(4)

    def attempt():
        with Session(engine, expire_on_commit=False) as s:
            gate.wait()
            try:
                SecureService(s, settings, provider(settings), clock).download(user(), grant.grant_id)
                results.append("ok")
            except Forbidden:
                results.append("denied")

    threads = [threading.Thread(target=attempt) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["denied", "denied", "denied", "ok"]


def test_audit_log_records_without_secrets_and_is_append_only(service, user, clock, approved,
                                                              session, settings):
    eid = approved()
    with pytest.raises(Forbidden):
        service.authorise(user("early"), eid)
    clock.now += 2 * HOUR
    service.download(user(), service.authorise(user(), eid).grant_id)
    events = service.history(user(), eid)["events"]
    seen = {(e.action, e.outcome) for e in events}
    assert {("encrypt", "success"), ("decide_release", "success"), ("authorise_access", "denied"),
            ("key_access", "success"), ("download", "success")} <= seen
    dump = " ".join(str(e.detail) for e in events)
    assert settings.master_keys.get_secret_value().split(":")[1] not in dump
    with pytest.raises(Forbidden):
        service.history(user(permissions=set()), eid)
    with pytest.raises(DBAPIError, match="append-only"):
        session.execute(text("DELETE FROM enc_audit_events"))
    session.rollback()


def test_api_workflow(engine, settings, clock, pdf, institution):
    def db():
        with Session(engine, expire_on_commit=False) as s:
            yield s

    app.dependency_overrides.update({get_session: db, get_settings: lambda: settings,
                                     get_clock: lambda: clock})

    def headers(sub, centre="C1"):
        token = jwt.encode({
            "sub": sub, "role_id": "r", "institution_id": institution, "centre_id": centre,
            "permissions": sorted(auth.ALL_PERMISSIONS), "exp": int(time.time()) + 600,
            "aud": settings.jwt_audience, "iss": settings.jwt_issuer},
            settings.jwt_secret.get_secret_value(), algorithm="HS256")
        return {"Authorization": f"Bearer {token}"}

    try:
        client, base = TestClient(app), "/api/v1/secure"
        query = {"document_id": "api-1", "paper_id": "P", "exam_id": "E", "generation_id": "G",
                 "document_hash": crypto.sha256(pdf)}
        assert client.post(f"{base}/documents", params=query, content=pdf).status_code == 401
        made = client.post(f"{base}/documents", params=query, content=pdf, headers=headers("enc"))
        assert made.status_code == 201, made.text
        assert "wrapped" not in made.text and "nonce" not in made.text
        url = f"{base}/documents/{made.json()['encryption_id']}"
        policy = config().model_dump(mode="json")
        assert client.put(f"{url}/release-policy", json=policy, headers=headers("adm")).status_code == 200
        v = {"policy_version": 1}
        assert client.post(f"{url}/approval-requests", json=v, headers=headers("req")).status_code == 200
        for who in ("a1", "a2"):
            r = client.post(f"{url}/approvals", json={**v, "approve": True}, headers=headers(who))
            assert r.status_code == 200, r.text
        assert client.post(f"{url}/access-grants", headers=headers("off")).status_code == 403
        clock.now += 2 * HOUR
        grant = client.post(f"{url}/access-grants", headers=headers("off")).json()
        got = client.post(f"{base}/access-grants/{grant['grant_id']}/download", headers=headers("off"))
        assert got.content == pdf and got.headers["cache-control"] == "no-store"
        assert client.post(f"{url}/rotate", json={"mode": "reencrypt"}, headers=headers("adm")).status_code == 200
        assert client.get(f"{url}/release-status", headers=headers("adm")).json()["status"] == "released"
        assert client.get(url, headers=headers("adm")).json()["key_version"] == 2
        assert client.post(f"{url}/revocations", json={"scope": "paper", "reason": "cancelled"},
                           headers=headers("adm")).json()["status"] == "revoked"
        assert client.get(f"{base}/audit", headers=headers("adm")).json()["events"]
    finally:
        app.dependency_overrides.clear()
