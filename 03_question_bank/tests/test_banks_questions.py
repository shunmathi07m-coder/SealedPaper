import json

import pytest
from conftest import ADMIN, API, AUTHOR, OFFICER, STUDENT, add, question, set_status
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError


def test_bank_create_update_archive(client, bank):
    r = client.patch(f"{API}/question-banks/{bank}", json={"description": "Unit 1"}, headers=ADMIN)
    assert r.json()["data"]["version"] == 2
    dup = {"name": "networks", "subject": "computer networks", "exam_category": "x",
           "academic_level": "UG"}
    assert client.post(f"{API}/question-banks", json=dup, headers=ADMIN).status_code == 409
    r = client.delete(f"{API}/question-banks/{bank}", headers=ADMIN)
    assert r.json()["data"]["status"] == "archived"
    assert client.get(f"{API}/question-banks", headers=ADMIN).json()["meta"]["total"] == 0
    archived = client.get(f"{API}/question-banks?status=archived", headers=ADMIN).json()
    assert archived["meta"]["total"] == 1


@pytest.mark.parametrize("fields", [
    {},
    {"question_type": "multiple_select", "correct_answer": ["A", "B"]},
    {"question_type": "true_false", "options": [], "correct_answer": False},
    {"question_type": "short_answer", "options": [], "correct_answer": "443"},
    {"question_type": "descriptive", "options": [], "correct_answer": None},
])
def test_all_question_types(client, bank, fields):
    created = add(client, bank, **fields)
    assert created["question_type"] == fields.get("question_type", "mcq")
    assert created["subject"] == "Computer Networks"


@pytest.mark.parametrize("fields", [
    {"correct_answer": ["A", "B"]},
    {"correct_answer": ["Z"]},
    {"options": [{"key": "A", "text": "1"}]},
    {"marks": "-1"},
    {"negative_marks": "3"},
    {"question_type": "true_false", "options": [], "correct_answer": "maybe"},
    {"question_type": "short_answer", "correct_answer": ["x"]},
    {"question_text": "bad\u0000text"},
])
def test_invalid_questions(client, bank, fields):
    r = client.post(f"{API}/question-banks/{bank}/questions", json=question(**fields),
                    headers=ADMIN)
    assert r.status_code == 422 and r.json()["success"] is False


def test_search_filter_pagination(client, bank):
    add(client, bank)
    add(client, bank, question_text="Explain 100% of TCP", difficulty="hard", topic="TCP",
        tags=["transport"], marks="5")
    add(client, bank, question_text="What is UDP?", topic="UDP", tags=["transport", "web"])

    def total(query):
        r = client.get(f"{API}/questions?{query}", headers=ADMIN)
        assert r.status_code == 200, r.text
        return r.json()["meta"]["total"]

    assert total("difficulty=hard") == 1
    assert total("topic=udp") == 1
    assert total("tags=transport&tags=web") == 1
    assert total("marks=5") == 1
    assert total("question_type=mcq&exam_category=semester&subject=computer%20networks") == 3
    assert total("q=100%25") == 1
    assert total("q=TLS") == 0  # explanations are never searched
    r = client.get(f"{API}/question-banks/{bank}/questions?page=2&page_size=2", headers=ADMIN)
    assert r.json()["meta"] == {"page": 2, "page_size": 2, "total": 3, "pages": 2}
    assert len(r.json()["data"]) == 1
    assert client.get(f"{API}/questions?page_size=101", headers=ADMIN).status_code == 422
    assert client.get(f"{API}/question-banks?q=netw", headers=ADMIN).json()["meta"]["total"] == 1


def test_duplicates_rejected(client, bank):
    add(client, bank)
    r = client.post(f"{API}/question-banks/{bank}/questions", headers=ADMIN,
                    json=question(question_text="  which port  does https use? "))
    assert r.status_code == 409 and r.json()["error"]["code"] == "duplicate_question"


def test_versioning_and_snapshot(client, bank):
    qid = add(client, bank)["question_id"]
    url = f"{API}/question-banks/{bank}/snapshot"
    first = client.get(url, headers=ADMIN)
    version = json.loads(first.content)["bank"]["version"]
    assert client.get(url, headers=ADMIN).content == first.content

    r = client.patch(f"{API}/questions/{qid}", json={"marks": "3"}, headers=AUTHOR)
    assert r.json()["data"]["version"] == 2
    assert client.get(url, headers=ADMIN).content != first.content
    assert client.get(f"{url}?version={version}", headers=ADMIN).content == first.content

    history = client.get(f"{API}/questions/{qid}/versions", headers=ADMIN).json()["data"]
    assert [h["marks"] for h in history] == ["3.00", "2.00"]
    client.delete(f"{API}/questions/{qid}", headers=ADMIN)
    assert json.loads(client.get(url, headers=ADMIN).content)["question_count"] == 0
    assert client.get(f"{url}?version={version}", headers=ADMIN).content == first.content
    assert client.get(f"{url}?version=99", headers=ADMIN).status_code == 404

    # Status changes alone do not alter committed content.
    add(client, bank)
    before = client.get(url, headers=ADMIN).content
    set_status(client, bank, "under_review", "approved")
    assert client.get(url, headers=ADMIN).content == before


def test_workflow_and_assignment(client, bank):
    r = client.put(f"{API}/question-banks/{bank}/status", json={"status": "under_review"},
                   headers=ADMIN)
    assert r.status_code == 409  # empty bank
    qid = add(client, bank)["question_id"]
    exams = f"{API}/question-banks/{bank}/exams"
    assert client.post(exams, json={"exam_id": 1}, headers=OFFICER).status_code == 404
    set_status(client, bank, "under_review", "approved")
    assert client.patch(f"{API}/questions/{qid}", json={"marks": "3"},
                        headers=ADMIN).status_code == 409
    assert client.post(exams, json={"exam_id": 99}, headers=OFFICER).status_code == 404
    assert client.post(exams, json={"exam_id": 1}, headers=OFFICER).status_code == 201
    assert client.post(exams, json={"exam_id": 1}, headers=OFFICER).status_code == 409
    listed = client.get(f"{API}/exams/1/question-banks", headers=OFFICER).json()["data"]
    assert listed[0]["assigned_version"] == 2
    assert client.delete(f"{exams}/1", headers=OFFICER).status_code == 200


def test_permissions_and_answer_protection(client, bank):
    qid = add(client, bank)["question_id"]
    body = {"name": "n", "subject": "s", "exam_category": "c", "academic_level": "UG"}
    for headers in (AUTHOR, OFFICER, STUDENT):
        assert client.post(f"{API}/question-banks", json=body, headers=headers).status_code == 403
    assert client.get(f"{API}/questions", headers=STUDENT).status_code == 403
    assert client.get(f"{API}/questions").status_code == 401
    # Unapproved content is invisible to officers.
    assert client.get(f"{API}/questions/{qid}", headers=OFFICER).status_code == 404
    assert client.get(f"{API}/questions", headers=OFFICER).json()["data"] == []

    set_status(client, bank, "under_review", "approved")
    for url in (f"{API}/questions/{qid}", f"{API}/questions",
                f"{API}/question-banks/{bank}/questions"):
        r = client.get(url, headers=OFFICER)
        assert r.status_code == 200
        assert "correct_answer" not in r.text and "explanation" not in r.text
    for suffix in ("export", "snapshot"):
        for headers in (OFFICER, AUTHOR, STUDENT):
            r = client.get(f"{API}/question-banks/{bank}/{suffix}", headers=headers)
            assert r.status_code == 403
    assert client.get(f"{API}/questions/{qid}/versions", headers=OFFICER).status_code == 403
    assert client.get(f"{API}/questions/{qid}", headers=AUTHOR).json()["data"]["correct_answer"]


def test_auth_is_closed_by_default(client, monkeypatch):
    monkeypatch.setenv("QB_DEV_AUTH", "false")
    assert client.get(f"{API}/questions", headers=ADMIN).status_code == 503


def test_database_constraints(client, bank, engine):
    add(client, bank)
    for statement, error in (
        ("UPDATE questions SET question_bank_id = 999", IntegrityError),
        ("DELETE FROM question_banks", IntegrityError),
        ("UPDATE questions SET marks = 0", IntegrityError),
        ("UPDATE question_versions SET version = 9", DBAPIError),
        ("DELETE FROM question_bank_versions", DBAPIError),
    ):
        with pytest.raises(error), engine.begin() as c:
            c.execute(text(statement))
