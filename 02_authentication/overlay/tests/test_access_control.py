import time
from uuid import uuid4

import pytest
from fastapi import APIRouter, Depends
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from app.models import Role
from app.modules.auth import permissions_required, require_permission, require_role
from app.modules.auth.rbac import RoleName
from tests.auth.conftest import AUTH
from tests.conftest import API

SYSADMIN = RoleName.SYSTEM_ADMINISTRATOR
EXAMADMIN = RoleName.EXAMINATION_ADMINISTRATOR
OFFICER = RoleName.EXAMINATION_OFFICER
OPERATOR = RoleName.CENTRE_OPERATOR
AUDITOR = RoleName.SECURITY_AUDITOR
INVESTIGATOR = RoleName.INVESTIGATOR
RESOURCES = ["roles", "users", "centres", "exams", "question-banks", "questions", "papers",
             "distributions", "security-events", "audit-logs"]


@pytest.mark.parametrize("resource", RESOURCES)
def test_core_routes_require_login(client, resource):
    assert client.get(f"{API}/{resource}").status_code == 401
    assert client.get(f"{API}/{resource}/{uuid4()}").status_code == 401
    if resource != "audit-logs":
        assert client.post(f"{API}/{resource}", json={}).status_code == 401
        assert client.patch(f"{API}/{resource}/{uuid4()}", json={}).status_code == 401


READABLE = {
    SYSADMIN: {"roles", "users", "centres", "security-events", "audit-logs"},
    EXAMADMIN: {"users", "centres", "exams", "question-banks", "questions", "papers",
                "distributions"},
    OFFICER: {"centres", "exams", "question-banks", "questions", "papers", "distributions"},
    OPERATOR: set(),
    AUDITOR: {"users", "centres", "exams", "distributions", "security-events", "audit-logs"},
    INVESTIGATOR: {"exams", "papers", "distributions", "security-events", "audit-logs"},
}


@pytest.mark.parametrize("role", list(RoleName))
def test_read_matrix(client, signed_in, role):
    _, _, headers = signed_in("someone", role)
    allowed = {r for r in RESOURCES if client.get(f"{API}/{r}", headers=headers).status_code == 200}
    assert allowed == READABLE[role]


def test_separation_of_duties_on_papers(client, signed_in):
    _, _, admin = signed_in("boss", EXAMADMIN)
    officer_user, _, officer = signed_in("officer", OFFICER)
    exam = client.post(f"{API}/exams", headers=admin, json={
        "code": "E1", "title": "T", "subject": "S", "duration_minutes": 60}).json()["data"]
    paper = {"exam_id": exam["exam_id"], "variant_code": "A"}
    assert client.post(f"{API}/papers", json={**paper, "status": "sealed"},
                       headers=officer).status_code == 403
    assert client.post(f"{API}/papers", json={**paper, "generated_by_user_id": str(uuid4())},
                       headers=officer).status_code == 403
    created = client.post(f"{API}/papers", headers=officer,
                          json={**paper, "generated_by_user_id": str(officer_user.user_id)})
    assert created.status_code == 201
    url = f"{API}/papers/{created.json()['data']['paper_id']}"
    assert client.patch(url, json={"status": "sealed"}, headers=officer).status_code == 403
    assert client.post(f"{API}/papers", json={**paper, "variant_code": "B"},
                       headers=admin).status_code == 403
    assert client.patch(url, json={"status": "sealed"}, headers=admin).status_code == 200


def test_audit_records_the_real_actor(client, signed_in):
    user, _, admin = signed_in("root", SYSADMIN)
    centre = client.post(f"{API}/centres", headers=admin,
                         json={"code": "C", "name": "N", "city": "Chennai"}).json()["data"]
    logs = client.get(f"{API}/audit-logs?entity_id={centre['centre_id']}", headers=admin)
    assert logs.json()["data"][0]["actor_user_id"] == str(user.user_id)


def test_centre_operator_sees_only_own_centre(client, db, signed_in, make_user):
    _, _, admin = signed_in("root", SYSADMIN)
    own, other = (client.post(f"{API}/centres", headers=admin, json={
        "code": c, "name": c, "city": "Chennai"}).json()["data"]["centre_id"] for c in ("A", "B"))
    _, _, operator = signed_in("desk", OPERATOR, centre_id=own)
    url = f"{API}/distributions"
    assert client.get(f"{url}?centre_id={own}", headers=operator).status_code == 200
    assert client.get(f"{url}?centre_id={other}", headers=operator).status_code == 403
    assert client.get(url, headers=operator).status_code == 403
    assert client.get(f"{url}/{uuid4()}", headers=operator).status_code == 403


def test_privilege_escalation_is_blocked(client, db, signed_in):
    admin_user, _, admin = signed_in("root", SYSADMIN)
    officer_user, _, officer = signed_in("asha", OFFICER)
    roles = dict(db.execute(select(Role.name, Role.role_id)).all())
    me = f"{API}/users/{officer_user.user_id}"
    change = {"role_id": str(roles[SYSADMIN])}
    assert client.patch(me, json=change, headers=officer).status_code == 403
    own = f"{API}/users/{admin_user.user_id}"
    assert client.patch(own, json={"status": "inactive"}, headers=admin).status_code == 403
    assert client.delete(f"{API}/roles/{roles[OFFICER]}", headers=admin).status_code == 403
    assert client.patch(f"{API}/roles/{roles[OFFICER]}", json={"name": "x"},
                        headers=admin).status_code == 403
    assert client.put(f"{AUTH}/roles/{roles[SYSADMIN]}/permissions",
                      json={"permissions": ["question_banks.view"]},
                      headers=admin).status_code == 403


def test_delegated_user_manager_cannot_touch_system_administrators(client, db, signed_in):
    admin_user, _, admin = signed_in("root", SYSADMIN)
    _, _, auditor = signed_in("aud", AUDITOR)
    roles = dict(db.execute(select(Role.name, Role.role_id)).all())
    grants = {"permissions": ["users.view", "users.manage"]}
    assert client.put(f"{AUTH}/roles/{roles[AUDITOR]}/permissions", json=grants,
                      headers=admin).status_code == 200
    assert client.post(f"{AUTH}/users/{admin_user.user_id}/deactivate",
                       headers=auditor).status_code == 403
    assert client.post(f"{AUTH}/users/{admin_user.user_id}/password-reset",
                       headers=auditor).status_code == 403
    assert client.post(f"{API}/users", headers=auditor, json={
        "username": "evil", "email": "e@example.com", "full_name": "E",
        "role_id": str(roles[SYSADMIN])}).status_code == 403


def test_permission_changes_apply_immediately(client, db, signed_in):
    _, _, admin = signed_in("root", SYSADMIN)
    _, _, officer = signed_in("asha", OFFICER)
    role_id = db.scalar(select(Role.role_id).where(Role.name == OFFICER.value))
    assert client.get(f"{API}/exams", headers=officer).status_code == 200
    client.put(f"{AUTH}/roles/{role_id}/permissions", json={"permissions": []}, headers=admin)
    assert client.get(f"{API}/exams", headers=officer).status_code == 403


def test_dependencies_for_other_modules(app, client, signed_in):
    router = APIRouter(prefix="/probe")

    @router.get("/permission")
    def by_permission(user=Depends(require_permission("leaks.investigate"))):
        return {"user": user.username}

    @router.get("/role")
    def by_role(user=Depends(require_role("investigator"))):
        return {"user": user.username}

    @router.get("/decorated/{item}")
    @permissions_required("leaks.investigate")
    def decorated(item: int):
        return {"item": item}

    app.include_router(router)
    _, _, inspector = signed_in("ins", INVESTIGATOR)
    _, _, officer = signed_in("off", OFFICER)
    for path in ("/probe/permission", "/probe/role", "/probe/decorated/1"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=officer).status_code == 403
        assert client.get(path, headers=inspector).status_code == 200


def ticket(client, headers):
    return client.post(f"{AUTH}/ws-ticket", headers=headers).json()["data"]["ticket"]


def rejected(client, url, **options):
    with pytest.raises(WebSocketDisconnect) as info:
        with client.websocket_connect(url, **options) as socket:
            socket.receive_json()
    assert info.value.code == 1008


def test_websocket_authentication(client, signed_in):
    _, _, headers = signed_in("aud", AUDITOR)
    url = "/ws/events?channels=security"
    rejected(client, url)
    value = ticket(client, headers)
    with client.websocket_connect(f"{url}&ticket={value}") as socket:
        assert socket.receive_json()["type"] == "connection.ready"
    rejected(client, f"{url}&ticket={value}")  # single use
    with client.websocket_connect(url, headers=headers) as socket:
        assert socket.receive_json()["type"] == "connection.ready"
    rejected(client, f"/ws/events?ticket={ticket(client, headers)}")  # not every channel


def test_websocket_closes_after_logout(client, signed_in):
    _, _, headers = signed_in("aud", AUDITOR)
    with client.websocket_connect("/ws/events?channels=security", headers=headers) as socket:
        socket.receive_json()
        client.post(f"{AUTH}/logout", headers=headers)
        time.sleep(0.4)
        with pytest.raises(WebSocketDisconnect):
            socket.receive_json()
