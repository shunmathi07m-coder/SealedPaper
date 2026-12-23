"""CSV / Excel / JSON parsing, import preview and confirm, and export."""
import csv
import io
import json
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

from openpyxl import Workbook, load_workbook
from pydantic import ValidationError
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import config
from app.integration import Principal
from app.qbank import service
from app.qbank.errors import QBankError, not_found
from app.qbank.models import ImportBatch, Question, QuestionBank, QuestionStatus
from app.qbank.schemas import QuestionInput

OPTION_COLUMNS = [f"option_{c}" for c in "abcdefghij"]
COLUMNS = ["question_type", "question_text", "subject", "topic", "difficulty", "marks",
           "negative_marks", *OPTION_COLUMNS, "correct_answer", "explanation", "tags", "status"]
REQUIRED = {"question_type", "question_text", "topic", "difficulty", "marks"}
EXPORT_ONLY = {"question_id", "question_bank_id", "version", "created_at", "updated_at"}
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _bad_file(message: str) -> QBankError:
    return QBankError(400, "invalid_file", message)


def split_list(cell: str) -> list[str]:
    """Split on '|'. A literal pipe or backslash is written as \\| or \\\\."""
    parts, current, i = [], "", 0
    while i < len(cell):
        if cell[i] == "\\" and i + 1 < len(cell) and cell[i + 1] in "|\\":
            current += cell[i + 1]
            i += 2
            continue
        if cell[i] == "|":
            parts.append(current)
            current = ""
        else:
            current += cell[i]
        i += 1
    parts.append(current)
    return [p.strip() for p in parts if p.strip()]


def join_list(items: list[str]) -> str:
    return "|".join(i.replace("\\", "\\\\").replace("|", "\\|") for i in items)


def _from_table_row(row: dict[str, str]) -> dict:
    """Turn one flat spreadsheet row into QuestionInput data."""
    data = {k: v for k, v in row.items() if v != "" and k not in OPTION_COLUMNS}
    data["options"] = [{"key": c[-1].upper(), "text": row[c]}
                       for c in OPTION_COLUMNS if row.get(c)]
    kind = data.get("question_type", "").lower()
    if "question_type" in data:
        data["question_type"] = kind
    for field in ("difficulty", "status"):
        if field in data:
            data[field] = data[field].lower()
    if "tags" in data:
        data["tags"] = split_list(data["tags"])
    answer = data.get("correct_answer")
    if answer and kind in ("mcq", "multiple_select", "short_answer"):
        data["correct_answer"] = split_list(answer)
    return data


def _table_rows(header: list[str], body) -> list[tuple[int, dict]]:
    header = [h.strip().lower() for h in header]
    while header and not header[-1]:
        header.pop()
    unknown = [h for h in header if h not in COLUMNS]
    if unknown:
        raise _bad_file(f"Unknown column(s): {', '.join(map(repr, unknown))}")
    if len(set(header)) != len(header):
        raise _bad_file("Duplicate column names")
    missing = REQUIRED - set(header)
    if missing:
        raise _bad_file(f"Missing required column(s): {', '.join(sorted(missing))}")
    rows = []
    for number, values in enumerate(body, start=2):  # row 1 is the header
        values = [v.strip() for v in values]
        if not any(values):
            continue
        if any(values[len(header):]):
            rows.append((number, {"__error__": "row has more cells than the header"}))
        else:
            padded = values + [""] * (len(header) - len(values))
            rows.append((number, _from_table_row(dict(zip(header, padded)))))
        if len(rows) > config.MAX_IMPORT_ROWS:
            break
    return rows


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _parse_csv(content: bytes):
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    header = next(reader, None)
    if header is None:
        raise _bad_file("File is empty")

    def unguard(v: str) -> str:  # undo the export's formula guard
        return v[1:] if v.startswith("'") and v[1:].startswith(FORMULA_PREFIXES) else v

    return _table_rows(header, ([unguard(v) for v in row] for row in reader))


def _parse_xlsx(content: bytes):
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        if sum(i.file_size for i in archive.infolist()) > config.MAX_IMPORT_BYTES * 10:
            raise _bad_file("Workbook is too large when uncompressed")
    book = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
    try:
        rows = book.worksheets[0].iter_rows(values_only=True)
        header = next(rows, None)
        if header is None:
            raise _bad_file("File is empty")
        return _table_rows([_cell(v) for v in header], ([_cell(v) for v in r] for r in rows))
    finally:
        book.close()


def _parse_json(content: bytes):
    document = json.loads(content.decode("utf-8-sig"))
    if isinstance(document, dict):
        document = document.get("questions")
    if not isinstance(document, list):
        raise _bad_file("Expected a list, or an object with a 'questions' list")
    return [(n, {k: v for k, v in item.items() if k not in EXPORT_ONLY}
             if isinstance(item, dict) else {"__error__": "record is not an object"})
            for n, item in enumerate(document, start=1)]


def parse(filename: str, content: bytes) -> list[tuple[int, dict]]:
    parsers = {"csv": _parse_csv, "xlsx": _parse_xlsx, "json": _parse_json}
    extension = filename.rsplit(".", 1)[-1].lower()
    if extension not in parsers:
        raise _bad_file("Only .csv, .xlsx and .json files are supported")
    if len(content) > config.MAX_IMPORT_BYTES:
        raise QBankError(413, "file_too_large", "Import file is too large")
    try:
        rows = parsers[extension](content)
    except QBankError:
        raise
    except Exception as exc:  # any malformed input is the client's error
        raise _bad_file(f"Could not read the file ({type(exc).__name__})") from None
    if not rows:
        raise _bad_file("No records found")
    if len(rows) > config.MAX_IMPORT_ROWS:
        raise _bad_file(f"Too many records (limit {config.MAX_IMPORT_ROWS})")
    return rows


def _evaluate(db: Session, bank: QuestionBank, rows: list[tuple[int, dict]]) -> list[dict]:
    seen: dict[str, int] = {}
    results = []
    for number, raw in rows:
        result = {"row": number, "status": "invalid", "errors": [], "question": None}
        results.append(result)
        if "__error__" in raw:
            result["errors"] = [raw["__error__"]]
            continue
        try:
            data = QuestionInput.model_validate(raw)
        except ValidationError as exc:
            result["errors"] = [
                f"{'.'.join(map(str, e['loc'])) or 'record'}: {e['msg']}" for e in exc.errors()]
            continue
        digest = service.content_hash(data)
        existing = service.find_duplicate(db, bank.question_bank_id, digest)
        result["question"] = data.model_dump(mode="json")
        if existing:
            result.update(status="duplicate", errors=[f"duplicate of question_id {existing}"])
        elif digest in seen:
            result.update(status="duplicate", errors=[f"duplicate of row {seen[digest]}"])
        else:
            result["status"] = "valid"
            seen[digest] = number
    return results


def _summary(results: list[dict]) -> dict:
    counts = {s: sum(r["status"] == s for r in results) for s in ("valid", "invalid", "duplicate")}
    return {"total": len(results), **counts}


def preview(db: Session, bank_id: int, filename: str, content: bytes, user: Principal) -> dict:
    bank = service.editable_bank(db, bank_id, user)
    results = _evaluate(db, bank, parse(filename, content))
    expiry = datetime.now(UTC) - timedelta(hours=config.IMPORT_TTL_HOURS)
    db.execute(delete(ImportBatch).where(ImportBatch.created_at < expiry))
    batch = ImportBatch(
        batch_id=str(uuid.uuid4()), question_bank_id=bank_id, created_by=user.user_id,
        rows=[{"row": r["row"], "status": r["status"], "errors": r["errors"],
               "question": r["question"]} for r in results])
    db.add(batch)
    db.commit()
    return {"batch_id": batch.batch_id, "summary": _summary(results), "rows": results}


def confirm(db: Session, bank_id: int, batch_id: str, skip_invalid: bool,
            user: Principal) -> dict:
    bank = service.editable_bank(db, bank_id, user)  # lock first: serialises confirms
    batch = db.get(ImportBatch, batch_id, populate_existing=True)
    if batch is None or batch.question_bank_id != bank_id:
        raise not_found("Import batch")
    if batch.confirmed_at:
        raise QBankError(409, "already_confirmed", "This import was already confirmed")
    if batch.created_at < datetime.now(UTC) - timedelta(hours=config.IMPORT_TTL_HOURS):
        raise QBankError(410, "preview_expired", "Preview expired; upload the file again")

    # Re-validate: the bank may have changed since the preview.
    rows = [(r["row"], r["question"] or {"__error__": "; ".join(r["errors"])})
            for r in batch.rows]
    results = _evaluate(db, bank, rows)
    rejected = [{k: r[k] for k in ("row", "status", "errors")}
                for r in results if r["status"] != "valid"]
    if rejected and not skip_invalid:
        raise QBankError(409, "import_has_errors",
                         "Fix the file, or confirm with skip_invalid=true", rejected)
    valid = [r for r in results if r["status"] == "valid"]
    if not valid:
        raise QBankError(409, "nothing_to_import", "No valid records to import", rejected)
    ids = [service.insert_question(db, bank, QuestionInput.model_validate(r["question"]),
                                   user).question_id for r in valid]
    batch.confirmed_at = datetime.now(UTC)
    service.record_bank_version(db, bank, user)
    db.commit()
    return {"imported": len(ids), "question_ids": ids, "skipped": rejected,
            "bank_version": bank.version}


def export(db: Session, bank: QuestionBank, fmt: str) -> tuple[bytes, str]:
    questions = db.scalars(
        select(Question).where(Question.question_bank_id == bank.question_bank_id,
                               Question.status != QuestionStatus.ARCHIVED)
        .order_by(Question.question_id)).all()
    records = []
    for q in questions:
        record = {f: getattr(q, f) for f in service.QUESTION_FIELDS}
        record.update(marks=str(q.marks), negative_marks=str(q.negative_marks))
        records.append(record)

    if fmt == "json":
        meta = {k: getattr(bank, k) for k in (
            "question_bank_id", "name", "subject", "exam_category", "description",
            "academic_level", "version")}
        document = {"bank": meta, "questions": records}
        return json.dumps(document, ensure_ascii=False, indent=2).encode(), "application/json"

    table = [COLUMNS]
    for record in records:
        flat = {**record, **{f"option_{o['key'].lower()}": o["text"] for o in record["options"]}}
        if record["question_type"] in ("mcq", "multiple_select", "true_false"):
            # Re-key options to A..J so custom keys fit the fixed columns.
            keys = {o["key"]: chr(65 + i) for i, o in enumerate(record["options"])}
            flat = {k: v for k, v in flat.items() if k not in OPTION_COLUMNS}
            if record["question_type"] != "true_false":
                flat.update({f"option_{keys[o['key']].lower()}": o["text"]
                             for o in record["options"]})
                flat["correct_answer"] = [keys[k] for k in record["correct_answer"]]
        if isinstance(flat["correct_answer"], list):
            flat["correct_answer"] = join_list(flat["correct_answer"])
        flat["tags"] = join_list(record["tags"])
        table.append([_cell(flat.get(c)) for c in COLUMNS])

    if fmt == "csv":
        out = io.StringIO(newline="")
        csv.writer(out).writerows(
            [["'" + v if v.startswith(FORMULA_PREFIXES) else v for v in row] for row in table])
        return out.getvalue().encode("utf-8-sig"), "text/csv; charset=utf-8"

    book = Workbook()
    sheet = book.active
    sheet.title = "questions"
    for r, row in enumerate(table, start=1):
        for c, value in enumerate(row, start=1):
            cell = sheet.cell(row=r, column=c, value=value or None)
            if value:
                cell.data_type = "s"  # never let text be evaluated as a formula
    out = io.BytesIO()
    book.save(out)
    return out.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
