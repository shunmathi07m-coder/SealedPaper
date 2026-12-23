import json
import os
from pathlib import Path

import pytest

TEST_URL = os.getenv("TEST_DATABASE_URL", "postgresql+psycopg://qb:qb@localhost/qb_test")
# The suite wipes this database, so it must be a dedicated one.
assert TEST_URL.rsplit("/", 1)[-1].split("?")[0].endswith("_test"), "use a *_test database"
os.environ["DATABASE_URL"] = TEST_URL
os.environ["QB_DEV_AUTH"] = "true"

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402

from app.main import app  # noqa: E402

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
ADMIN = {"X-User-Id": "1", "X-Role": "admin"}
OFFICER = {"X-User-Id": "3", "X-Role": "exam_officer"}
AUTHOR = {"X-User-Id": "2", "X-Role": "question_author"}
API = "/api/v1"


def sample(name):
    return json.loads((SAMPLES / name).read_text("utf-8"))


@pytest.fixture(scope="session")
def db_engine():
    engine = create_engine(TEST_URL)
    with engine.begin() as c:
        c.exec_driver_sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
        c.exec_driver_sql("CREATE TABLE users (user_id INTEGER PRIMARY KEY);"
                          "CREATE TABLE exams (exam_id INTEGER PRIMARY KEY)")
    qbank, own = Config("qbank_alembic.ini"), Config("alembic.ini")
    command.upgrade(qbank, "head")
    command.upgrade(own, "head")
    command.downgrade(own, "base")
    command.upgrade(own, "head")
    command.check(own)
    yield engine
    engine.dispose()


@pytest.fixture
def client(db_engine):
    with db_engine.begin() as c:
        c.exec_driver_sql("TRUNCATE question_banks, users, exams RESTART IDENTITY CASCADE")
        c.exec_driver_sql("ALTER SEQUENCE exam_blueprints_blueprint_id_seq RESTART")
        c.exec_driver_sql("INSERT INTO users VALUES (1),(2),(3); INSERT INTO exams VALUES (1),(2)")
    with TestClient(app) as test_client:
        yield test_client


def post(client, path, body=None, headers=ADMIN, status=(200, 201)):
    r = client.post(f"{API}{path}", json=body, headers=headers)
    assert r.status_code in status, r.text
    return r.json()


def load_bank(client, approve=True):
    """Create, fill, approve and assign the sample bank through the public API."""
    data = sample("question_bank.json")
    bank_id = post(client, "/question-banks", data["bank"])["data"]["question_bank_id"]
    r = client.post(f"{API}/question-banks/{bank_id}/imports", headers=ADMIN, files={
        "file": ("q.json", json.dumps(data["questions"]).encode())})
    assert r.json()["data"]["summary"]["valid"] == len(data["questions"]), r.text
    post(client, f"/question-banks/{bank_id}/imports/{r.json()['data']['batch_id']}/confirm", {})
    if approve:
        for status in ("under_review", "approved"):
            client.put(f"{API}/question-banks/{bank_id}/status", json={"status": status},
                       headers=ADMIN)
        post(client, f"/question-banks/{bank_id}/exams", {"exam_id": 1})
    return bank_id


def make_blueprint(client, name="blueprint_end_semester.json", **changes):
    body = {**sample(name), **changes}
    return post(client, "/blueprints", body)["data"]["blueprint_id"]
