import secrets
from datetime import timedelta

from fastapi import FastAPI, Header
from fastapi.testclient import TestClient

from sealedpaper_vg import api
from sealedpaper_vg.interfaces import Principal

from helpers import ALL


def client_for(h):
    app = FastAPI()
    api.install(app)

    def principal(x_test_user: str = Header(default="")):  # test-only authentication
        if not x_test_user:
            raise api.Unauthenticated("no user")
        return Principal(x_test_user, frozenset() if x_test_user == "nobody" else ALL,
                         frozenset() if x_test_user == "outsider" else None)

    app.dependency_overrides[api.get_principal] = principal
    app.dependency_overrides[api.get_service] = lambda: h.svc
    return TestClient(app)


def test_full_flow_over_http(h):
    c = client_for(h)
    boss, contrib, auditor = ({"X-Test-User": u} for u in ("controller", "contributor", "auditor"))

    def post(url, who=boss, **body):
        response = c.post("/vg/v1" + url, headers=who, json=body or None)
        assert response.status_code < 300, response.text
        return response.json()

    bank = post("/question-bank-commitments", question_bank_id="QB-DEMO", version="1")
    bp = post("/blueprint-commitments", blueprint_id="BP-DEMO", version="1")
    s = post("/randomness/sessions", exam_id="EXAM-DEMO", paper_id="PAPER-1", generation_id="GEN-1",
             bank_commitment_id=bank["commitment_id"], blueprint_commitment_id=bp["commitment_id"],
             release_not_before=(h.clock() + timedelta(days=1)).isoformat())
    base = f"/randomness/sessions/{s['session_id']}"
    entropy = secrets.token_bytes(32)
    commitment, signature = h.signed(s["session_id"], entropy)
    post(base + "/contributions", contrib, commitment=commitment, signature=signature)
    post(base + "/reveal", contrib, entropy=entropy.hex())
    seed = post(base + "/seed")
    assert "seed" not in seed
    h.record()
    post("/generations/GEN-1/manifest")
    assert c.get("/vg/v1/public/manifests/GEN-1").status_code == 200
    assert c.get("/vg/v1/generations/GEN-1/audit-bundle", headers=auditor).status_code == 403
    h.clock.advance(days=2)
    post(base + "/audit-release", auditor)
    report = post("/generations/GEN-1/verify", auditor)
    assert report["status"] == "VERIFIED"
    assert c.get(f"/vg/v1/verification-reports/{report['report_id']}", headers=auditor).status_code == 200
    assert c.get("/vg/v1/generations/GEN-1/manifest", headers=auditor).status_code == 200
    assert c.get("/vg/v1" + base, headers=boss).status_code == 200


def test_auth_permissions_and_secret_not_echoed(h):
    h.full_run()
    c = client_for(h)
    url = "/vg/v1/generations/GEN-1/manifest"
    assert c.get(url).status_code == 401
    assert c.get(url, headers={"X-Test-User": "nobody"}).status_code == 403
    assert c.get(url, headers={"X-Test-User": "outsider"}).status_code == 403
    bad = "ff" * 100
    r = c.post("/vg/v1/randomness/sessions/x/reveal", headers={"X-Test-User": "contributor"},
               json={"entropy": bad})
    assert r.status_code == 422 and bad not in r.text


def test_default_dependencies_fail_closed():
    app = FastAPI()
    api.install(app)
    assert TestClient(app).get("/vg/v1/generations/x/manifest").status_code == 401
