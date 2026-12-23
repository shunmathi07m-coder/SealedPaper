"""Load the samples, generate papers and write sample manifests (development database only)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

samples = Path(__file__).resolve().parents[1] / "samples"
client = TestClient(app)
ADMIN = {"X-User-Id": "1", "X-Role": "admin"}


def call(method, path, **kwargs):
    response = client.request(method, "/api/v1" + path, headers=ADMIN, **kwargs)
    if response.status_code >= 400:
        sys.exit(f"{method} {path}: {response.text} (needs a fresh dev database, QB_DEV_AUTH=true)")
    return response.json()["data"]


def read(name):
    return json.loads((samples / name).read_text("utf-8"))


data = read("question_bank.json")
bank = call("POST", "/question-banks", json=data["bank"])["question_bank_id"]
batch = call("POST", f"/question-banks/{bank}/imports", files={
    "file": ("q.json", json.dumps(data["questions"]).encode())})["batch_id"]
call("POST", f"/question-banks/{bank}/imports/{batch}/confirm", json={})
for status in ("under_review", "approved"):
    call("PUT", f"/question-banks/{bank}/status", json={"status": status})
call("POST", f"/question-banks/{bank}/exams", json={"exam_id": 1})

(samples / "manifests").mkdir(exist_ok=True)
for name, count in (("end_semester", 2), ("quiz", 1)):
    body = {**read(f"blueprint_{name}.json"), "question_bank_id": bank}
    blueprint = call("POST", "/blueprints", json=body)["blueprint_id"]
    for paper in call("POST", f"/blueprints/{blueprint}/papers", json={"count": count}):
        manifest = call("GET", f"/papers/{paper['paper_id']}/manifest")
        target = samples / "manifests" / f"{name}_set{paper['set_number']}.json"
        target.write_text(json.dumps(manifest, indent=2), "utf-8")
        print("wrote", target.name)
