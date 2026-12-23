import io
import json
from pathlib import Path

import pytest
from conftest import ADMIN, API, AUTHOR, add, question
from openpyxl import load_workbook

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def upload(client, bank, name, content, headers=ADMIN):
    return client.post(f"{API}/question-banks/{bank}/imports",
                       files={"file": (name, content)}, headers=headers)


def confirm(client, bank, batch, skip=False):
    return client.post(f"{API}/question-banks/{bank}/imports/{batch}/confirm",
                       json={"skip_invalid": skip}, headers=ADMIN)


def total(client, bank):
    return client.get(f"{API}/question-banks/{bank}/questions", headers=ADMIN).json()["meta"]["total"]


@pytest.mark.parametrize("name", ["questions.csv", "questions.xlsx", "questions.json"])
def test_sample_imports_preview_then_confirm(client, bank, name):
    r = upload(client, bank, name, (SAMPLES / name).read_bytes())
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["summary"] == {"total": 5, "valid": 5, "invalid": 0, "duplicate": 0}
    assert total(client, bank) == 0  # preview saves nothing
    r = confirm(client, bank, data["batch_id"])
    assert r.status_code == 201, r.text
    assert r.json()["data"]["imported"] == 5 and r.json()["data"]["bank_version"] == 2
    assert total(client, bank) == 5
    assert confirm(client, bank, data["batch_id"]).status_code == 409


def test_invalid_and_duplicate_records(client, bank):
    r = upload(client, bank, "bad.csv", (SAMPLES / "questions_with_errors.csv").read_bytes())
    data = r.json()["data"]
    assert data["summary"] == {"total": 4, "valid": 1, "invalid": 2, "duplicate": 1}
    assert [x["row"] for x in data["rows"] if x["status"] != "valid"] == [3, 4, 5]
    assert all(x["errors"] for x in data["rows"] if x["status"] != "valid")
    rejected = confirm(client, bank, data["batch_id"])
    assert rejected.status_code == 409 and len(rejected.json()["error"]["details"]) == 3
    assert total(client, bank) == 0
    done = confirm(client, bank, data["batch_id"], skip=True).json()["data"]
    assert done["imported"] == 1 and len(done["skipped"]) == 3


def test_confirm_rechecks_duplicates(client, bank):
    content = json.dumps([question()]).encode()
    batch = upload(client, bank, "a.json", content).json()["data"]["batch_id"]
    add(client, bank)
    assert confirm(client, bank, batch).status_code == 409
    assert total(client, bank) == 1


@pytest.mark.parametrize("name,content", [
    ("a.txt", b"x"), ("a.csv", b""), ("a.csv", b"foo,bar\n1,2\n"), ("a.json", b"{broken"),
    ("a.json", b"[]"), ("a.xlsx", b"not a zip"),
])
def test_bad_files(client, bank, name, content):
    r = upload(client, bank, name, content)
    assert r.status_code == 400, r.text


def test_import_is_admin_only(client, bank):
    assert upload(client, bank, "a.json", b"[]", headers=AUTHOR).status_code == 403


@pytest.mark.parametrize("fmt", ["json", "csv", "xlsx"])
def test_export_round_trip(client, bank, fmt):
    add(client, bank, question_text='=HYPERLINK("x") is what?', options=[
        {"key": "X", "text": "a|b"}, {"key": "Y", "text": "-5"}], correct_answer=["Y"])
    add(client, bank, question_type="short_answer", question_text="Name it", options=[],
        correct_answer=["a|b", "c\\d"])
    add(client, bank, question_type="true_false", question_text="Sky is blue", options=[],
        correct_answer=True)
    r = client.get(f"{API}/question-banks/{bank}/export?format={fmt}", headers=ADMIN)
    assert r.status_code == 200
    if fmt == "xlsx":
        cell = load_workbook(io.BytesIO(r.content)).active["B2"]
        assert cell.data_type == "s"
    if fmt == "csv":
        assert "'=HYPERLINK" in r.content.decode("utf-8-sig")
    other = client.post(f"{API}/question-banks", headers=ADMIN, json={
        "name": "Copy", "subject": "Computer Networks", "exam_category": "Semester",
        "academic_level": "UG"}).json()["data"]["question_bank_id"]
    data = upload(client, other, f"export.{fmt}", r.content).json()["data"]
    assert data["summary"]["valid"] == 3, data
    first, second, third = (row["question"] for row in data["rows"])
    assert first["question_text"].startswith("=HYPERLINK")
    assert [o["text"] for o in first["options"]] == ["a|b", "-5"]
    assert second["correct_answer"] == ["a|b", "c\\d"]
    assert third["correct_answer"] is True
