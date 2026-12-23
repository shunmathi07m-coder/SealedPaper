from collections import Counter

import pytest
from conftest import (ADMIN, API, AUTHOR, OFFICER, load_bank, make_blueprint, post, sample)
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

SEED = "ab" * 32


def generate(client, blueprint, status=(201,), headers=ADMIN, **body):
    return post(client, f"/blueprints/{blueprint}/papers", body, headers, status)


def manifest(client, paper_id):
    return client.get(f"{API}/papers/{paper_id}/manifest", headers=ADMIN).json()["data"]


def test_generation_meets_blueprint(client):
    load_bank(client)
    blueprint = make_blueprint(client)
    assert post(client, f"/blueprints/{blueprint}/validate")["data"]["feasible"]
    paper = generate(client, blueprint, headers=OFFICER)["data"][0]
    m = manifest(client, paper["paper_id"])
    assert len(set(m["selected_question_ids"])) == 50
    assert m["difficulty_distribution"] == {"easy": 20, "medium": 20, "hard": 10}
    assert m["topic_distribution"] == {"Ports": 20, "Subnetting": 20, "Protocols": 10}
    assert m["marks_distribution"]["total"] == "100.00"
    assert m["question_bank_version"] == 2 and m["blueprint_version"] == 1
    content = client.get(f"{API}/papers/{paper['paper_id']}", headers=OFFICER)
    sections = content.json()["data"]["sections"]
    assert [len(s["questions"]) for s in sections] == [30, 15, 5]
    assert {q["question_type"] for q in sections[2]["questions"]} == {"descriptive"}
    assert "correct_answer" not in content.text


def test_multiple_variants_and_history(client):
    load_bank(client)
    blueprint = make_blueprint(client)
    papers = generate(client, blueprint, count=4)["data"]
    assert [p["set_number"] for p in papers] == [1, 2, 3, 4]
    assert len({p["generation_id"] for p in papers}) == 4
    orders = {tuple(manifest(client, p["paper_id"])["selected_question_ids"]) for p in papers}
    assert len(orders) == 4
    history = client.get(f"{API}/papers?blueprint_id={blueprint}", headers=ADMIN).json()
    assert history["meta"]["total"] == 4


def test_answer_key_follows_shuffled_options(client):
    load_bank(client)
    blueprint = make_blueprint(client, "blueprint_quiz.json")
    paper = generate(client, blueprint)["data"][0]["paper_id"]
    url = f"{API}/papers/{paper}?include_answers=true"
    assert client.get(url, headers=OFFICER).status_code == 403
    source = {q["question_text"]: q for q in sample("question_bank.json")["questions"]}
    for q in client.get(url, headers=ADMIN).json()["data"]["sections"][0]["questions"]:
        original = source[q["question_text"]]
        right = {o["text"] for o in original["options"] if o["key"] in original["correct_answer"]}
        assert {o["text"] for o in q["options"] if o["label"] in q["correct_answer"]} == right


def test_external_seed_reproducibility_and_secrecy(client, db_engine):
    load_bank(client)
    blueprint = make_blueprint(client)
    response = generate(client, blueprint, count=2, seed=SEED, seed_reference="round-7")
    paper = response["data"][0]["paper_id"]
    exported = client.get(f"{API}/papers/{paper}/manifest/export", headers=ADMIN)
    assert "attachment" in exported.headers["content-disposition"]
    assert exported.json()["seed"]["reference"] == "round-7"
    for body in (str(response), exported.text):
        assert SEED not in body and "digest" not in body
    again = generate(client, blueprint, status=(409,), count=2, seed=SEED)
    assert again["error"]["code"] == "already_generated"
    assert post(client, f"/papers/{paper}/verify", {"seed": SEED})["data"]["matches"]
    assert not post(client, f"/papers/{paper}/verify", {"seed": "cd" * 32})["data"]["matches"]
    bad = generate(client, blueprint, status=(422,), seed="1234")
    assert bad["error"]["code"] == "invalid_seed"


def test_papers_stay_pinned_after_bank_edits(client):
    bank = load_bank(client)
    blueprint = make_blueprint(client)
    paper = generate(client, blueprint, seed=SEED)["data"][0]["paper_id"]
    before = client.get(f"{API}/papers/{paper}", headers=ADMIN).json()
    qid = manifest(client, paper)["selected_question_ids"][0]
    client.put(f"{API}/question-banks/{bank}/status", json={"status": "draft"}, headers=ADMIN)
    client.patch(f"{API}/questions/{qid}", json={"question_text": "Changed"}, headers=ADMIN)
    assert generate(client, blueprint, status=(409,))["error"]["code"] == "bank_not_approved"
    assert client.get(f"{API}/papers/{paper}", headers=ADMIN).json() == before
    assert post(client, f"/papers/{paper}/verify", {"seed": SEED})["data"]["matches"]


def test_blueprint_versioning(client):
    load_bank(client)
    blueprint = make_blueprint(client)
    body = {**sample("blueprint_end_semester.json"), "duration_minutes": 120}
    r = client.put(f"{API}/blueprints/{blueprint}", json=body, headers=ADMIN)
    assert r.json()["data"]["version"] == 2
    old = client.get(f"{API}/blueprints/{blueprint}?version=1", headers=OFFICER).json()["data"]
    assert old["duration_minutes"] == 180 and old["latest_version"] == 2


def test_insufficient_bank_saves_nothing(client):
    load_bank(client)
    blueprint = make_blueprint(client, topic_distribution={"routing": 100})
    error = generate(client, blueprint, status=(422,))["error"]
    assert error["code"] == "blueprint_unsatisfiable"
    assert any(s["value"] == "routing" and s["available"] == 0 for s in error["details"])
    assert client.get(f"{API}/papers", headers=ADMIN).json()["meta"]["total"] == 0


def test_not_enough_distinct_sets_saves_nothing(client):
    load_bank(client)
    # Far fewer than 200 descriptive questions, so two disjoint choices of all 12 do not exist.
    blueprint = make_blueprint(
        client, total_questions=12, total_marks="60", difficulty_distribution=None,
        topic_distribution=None, sections=[{"name": "C", "question_count": 12,
                                            "marks_per_question": "5"}])
    error = generate(client, blueprint, status=(409,), count=2, distinct_by="selection")
    assert error["error"]["code"] == "not_enough_variants"
    assert client.get(f"{API}/papers", headers=ADMIN).json()["meta"]["total"] == 0


def test_bank_must_be_approved_and_assigned(client):
    load_bank(client, approve=False)
    blueprint = make_blueprint(client)
    assert generate(client, blueprint, status=(409,))["error"]["code"] == "bank_not_approved"


def test_unassigned_exam(client):
    load_bank(client)
    blueprint = make_blueprint(client, exam_id=2)
    assert generate(client, blueprint, status=(409,))["error"]["code"] == "bank_not_assigned"


@pytest.mark.parametrize("headers,expected", [(AUTHOR, 403), ({}, 401)])
def test_permissions(client, headers, expected):
    for path in ("/papers", "/blueprints/1", "/papers/x", "/papers/x/manifest"):
        assert client.get(f"{API}{path}", headers=headers).status_code == expected
    post(client, "/blueprints/1/papers", {}, headers, (expected,))
    post(client, "/blueprints", sample("blueprint_quiz.json"), OFFICER, (403,))


def test_generation_records_are_immutable(client, db_engine):
    load_bank(client)
    generate(client, make_blueprint(client))
    for statement in ("UPDATE generated_papers SET total_marks = '1'",
                      "DELETE FROM paper_questions"):
        with pytest.raises(DBAPIError), db_engine.begin() as c:
            c.execute(text(statement))
