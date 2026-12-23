import os

import pytest

TEST_URL = os.getenv("TEST_DATABASE_URL", "postgresql+psycopg://qb:qb@localhost/qb_test")
# The suite wipes this database, so it must be a dedicated one.
assert TEST_URL.rsplit("/", 1)[-1].split("?")[0].endswith("_test"), "use a *_test database"
os.environ["DATABASE_URL"] = TEST_URL
os.environ["QB_DEV_AUTH"] = "true"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from app.main import app  # noqa: E402

ADMIN = {"X-User-Id": "1", "X-Role": "admin"}
AUTHOR = {"X-User-Id": "2", "X-Role": "question_author"}
OFFICER = {"X-User-Id": "3", "X-Role": "exam_officer"}
STUDENT = {"X-User-Id": "3", "X-Role": "student"}
API = "/api/v1"


@pytest.fixture(scope="session")
def engine():
    engine = create_engine(TEST_URL)
    with engine.begin() as c:
        c.exec_driver_sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        c.exec_driver_sql("CREATE TABLE users (user_id INTEGER PRIMARY KEY);"
                          "CREATE TABLE exams (exam_id INTEGER PRIMARY KEY)")
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")  # prove the downgrade works too
    command.upgrade(cfg, "head")
    command.check(cfg)  # models and migration must agree
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def clean(engine):
    with engine.begin() as c:
        c.execute(text("TRUNCATE question_banks, users, exams RESTART IDENTITY CASCADE"))
        c.exec_driver_sql("INSERT INTO users VALUES (1),(2),(3); INSERT INTO exams VALUES (1),(2)")


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


def question(**overrides):
    base = {
        "question_type": "mcq", "question_text": "Which port does HTTPS use?",
        "topic": "Ports", "difficulty": "easy", "marks": "2", "negative_marks": "0.5",
        "options": [{"key": "A", "text": "80"}, {"key": "B", "text": "443"}],
        "correct_answer": ["B"], "explanation": "TLS default", "tags": ["Web"],
    }
    return {**base, **overrides}


@pytest.fixture
def bank(client):
    body = {"name": "Networks", "subject": "Computer Networks", "exam_category": "Semester",
            "academic_level": "UG"}
    r = client.post(f"{API}/question-banks", json=body, headers=ADMIN)
    assert r.status_code == 201, r.text
    return r.json()["data"]["question_bank_id"]


def add(client, bank_id, **overrides):
    r = client.post(f"{API}/question-banks/{bank_id}/questions",
                    json=question(**overrides), headers=ADMIN)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def set_status(client, bank_id, *statuses):
    for status in statuses:
        r = client.put(f"{API}/question-banks/{bank_id}/status",
                       json={"status": status}, headers=ADMIN)
        assert r.status_code == 200, r.text
