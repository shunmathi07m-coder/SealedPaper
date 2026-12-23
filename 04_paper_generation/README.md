# SealedPaper - Automated Paper Generation Engine

FastAPI + PostgreSQL + SQLAlchemy 2.0, Python 3.11+. No frontend, PDF, encryption or blockchain.

`app/qbank/`, `app/integration.py`, `app/config.py` and `qbank_migrations/` are copies of module 03
(Question Bank), included so this package runs on its own.

> The main backend's source was not available. `users.user_id`, `exams.exam_id`, integer ids,
> role names and the auth hookup are assumptions. See `docs/INTEGRATION.md`.

## Setup

Create the databases (`psql -U postgres` on Windows, `sudo -u postgres psql` on Linux):

```sql
CREATE USER qb WITH PASSWORD 'change-me';
CREATE DATABASE sealedpaper OWNER qb;
CREATE DATABASE qb_test OWNER qb;
```

Windows (PowerShell):

```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env          # set DATABASE_URL; QB_DEV_AUTH=true for local use only
python scripts/init_dev.py      # stand-in users/exams tables
alembic -c qbank_alembic.ini upgrade head
alembic upgrade head
python scripts/demo.py          # optional: sample data and manifests (fresh database)
uvicorn app.main:app --reload
```

Linux: the same, with `python3 -m venv .venv && source .venv/bin/activate` and `cp`.

API docs: http://127.0.0.1:8000/docs (send `X-User-Id: 1`, `X-Role: admin` with dev auth).

## Tests

The suite **erases** the test database.

```powershell
$env:TEST_DATABASE_URL="postgresql+psycopg://qb:change-me@localhost:5432/qb_test"
python -m pytest
```

```bash
TEST_DATABASE_URL=postgresql+psycopg://qb:change-me@localhost:5432/qb_test python -m pytest
```

## API (under /api/v1)

| Method | Path | Roles |
|---|---|---|
| POST | /blueprints | admin |
| PUT | /blueprints/{id} (full replacement, new version) | admin |
| GET | /blueprints/{id}?version=N | admin, exam_officer |
| POST | /blueprints/{id}/validate | admin, exam_officer |
| POST | /blueprints/{id}/papers (`count` 1-26) | admin, exam_officer |
| GET | /papers (history) | admin, exam_officer |
| GET | /papers/{id} (`include_answers=true`: admin) | admin, exam_officer |
| GET | /papers/{id}/manifest | admin, exam_officer |
| GET | /papers/{id}/manifest/export | admin, exam_officer |
| POST | /papers/{id}/verify | admin, exam_officer |

Generate request: `{"count": 3, "shuffle_options": true, "distinct_by": "arrangement",
"seed": "<64+ hex characters>", "seed_reference": "round-7"}`. All fields are optional.

## Behaviour

- The bank must be `approved` and assigned to the exam. Selection uses the **assigned** bank
  version. To use newer questions, approve the bank, unassign it and assign it again.
- A blueprint uses one question bank. Sections define count, marks, allowed types and negative
  marking. The blueprint's negative marks replace the question's own.
- Distributions are percentages of the question **count** and must give whole numbers.
  Topics not listed in `topic_distribution` (and likewise for difficulty and type) are excluded.
- A question's marks must equal the section's marks per question.
- Generation is all or nothing. Failures list the shortages.
- `distinct_by=arrangement` means no two papers of a blueprint share the same questions, order
  and option order. `selection` also requires a different set of questions. Neither limits
  how many questions two sets share.

## Randomness and seeds

HMAC-SHA256 counter generator with rejection sampling. Without `seed`, a seed is drawn from
`secrets` and discarded, so that paper cannot be regenerated (it is stored in full). With an
external seed, `/verify` regenerates and compares it. Plaintext seeds are never stored or
returned; only an internal SHA-256 digest is kept. Selection is random but not guaranteed to be
exactly uniform over every possible valid paper.
