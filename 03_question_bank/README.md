# SealedPaper - Question Bank Management Module

FastAPI + PostgreSQL + SQLAlchemy 2.0. Python 3.11+. No frontend, paper generation or cryptography.

> **Before integrating:** this was built without the existing backend's source. The table names
> (`users.user_id`, `exams.exam_id`), integer ids, role names and auth dependency are
> assumptions. See `docs/INTEGRATION.md`.

## 1. Create the databases (PostgreSQL 14+)

```sql
CREATE USER qb WITH PASSWORD 'change-me';
CREATE DATABASE sealedpaper OWNER qb;
CREATE DATABASE qb_test OWNER qb;
```

Run these in `psql -U postgres` (Windows) or `sudo -u postgres psql` (Linux).

## 2. Set up and run (standalone)

Windows (PowerShell):

```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env      # edit DATABASE_URL, set QB_DEV_AUTH=true for local use
python scripts/init_dev.py  # stand-in users/exams tables; skip if the real ones exist
alembic upgrade head
uvicorn app.main:app --reload
```

Linux:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # edit DATABASE_URL, set QB_DEV_AUTH=true for local use
python scripts/init_dev.py
alembic upgrade head
uvicorn app.main:app --reload
```

Swagger UI: http://127.0.0.1:8000/docs. With dev auth, send `X-User-Id: 1` and `X-Role: admin`.

## 3. Test

The suite **erases** the test database, including its whole `public` schema.

```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://qb:change-me@localhost:5432/qb_test"
python -m pytest
```

```bash
TEST_DATABASE_URL=postgresql+psycopg://qb:change-me@localhost:5432/qb_test python -m pytest
```

## Layout

| Path | Contents |
|---|---|
| `app/integration.py` | The only file to edit when integrating |
| `app/qbank/` | Models, schemas, rules, import/export, snapshot, routes |
| `alembic/` | Migration `0001` |
| `samples/` | Sample bank, CSV/Excel/JSON imports, a file with errors |
| `docs/` | API reference, integration guide, `openapi.json` |
| `tests/` | Tests, run against real PostgreSQL |

## Known limits

- Exam officers can read every approved bank; there is no per-exam officer scoping, because the
  foundation's officer-to-exam relation is unknown.
- Imports are processed synchronously (default limit 2000 rows, 5 MB).
- Only the first worksheet of an Excel file is read.
- Answers are stored unencrypted; encryption belongs to another module.
