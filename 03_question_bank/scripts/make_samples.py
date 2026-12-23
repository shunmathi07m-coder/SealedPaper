"""Regenerate the sample import files from samples/sample_question_bank.json."""
import csv
import json
import sys
from pathlib import Path

from openpyxl import Workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.qbank.transfer import COLUMNS, join_list  # noqa: E402

folder = Path(__file__).resolve().parents[1] / "samples"
questions = json.loads((folder / "sample_question_bank.json").read_text("utf-8"))["questions"]
(folder / "questions.json").write_text(
    json.dumps({"questions": questions}, indent=2), encoding="utf-8")

rows = [COLUMNS]
for q in questions:
    flat = dict(q)
    if q["question_type"] != "true_false":
        flat.update({f"option_{o['key'].lower()}": o["text"] for o in q.get("options", [])})
    answer = q.get("correct_answer")
    flat["correct_answer"] = (join_list(answer) if isinstance(answer, list)
                              else str(answer).lower() if isinstance(answer, bool) else answer)
    flat["tags"] = join_list(q.get("tags", []))
    rows.append([str(flat.get(c) or "") for c in COLUMNS])

with open(folder / "questions.csv", "w", newline="", encoding="utf-8") as handle:
    csv.writer(handle).writerows(rows)
book = Workbook()
for row in rows:
    book.active.append(row)
book.save(folder / "questions.xlsx")
