# SealedPaper — Module 07: Encryption and Controlled Release

AES-256-GCM encryption of examination PDFs, envelope key management, multi-person release
approval, centre-restricted one-time download grants and an append-only audit log.

**Read first:** the existing authentication module and backend were not available when this was
built. They connect through adapters (`docs/INTEGRATION.md`); check these against your real code.

## Setup

Python 3.11+ and PostgreSQL. Create a database:

    CREATE USER sealedpaper WITH PASSWORD 'change-me';
    CREATE DATABASE sealedpaper OWNER sealedpaper;

### Linux

    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env          # fill in database URL, master key, JWT secret
    alembic upgrade head
    uvicorn sealedpaper_secure.main:app

### Windows (PowerShell)

    py -3.11 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    Copy-Item .env.example .env   # fill in database URL, master key, JWT secret
    alembic upgrade head
    uvicorn sealedpaper_secure.main:app

API docs: http://localhost:8000/docs. Use HTTPS in any real deployment.

## Examples and tests

    python examples/roundtrip.py     # no database needed
    python examples/workflow.py      # full release flow; needs .env and migrations

Tests need PostgreSQL and **wipe the `public` schema** of the database you point them at:

    # Linux
    TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/sp_test pytest
    # Windows PowerShell
    $env:TEST_DATABASE_URL="postgresql+psycopg://user:pass@localhost/sp_test"; pytest

Tested on Linux, Python 3.12, PostgreSQL 16. The Windows steps have not been run.

## How release works

`draft → pending → approved → released`, or `rejected`, `revoked`, `expired`.

* Changing the policy starts a new version and discards earlier approvals.
* Each user decides once per version. One rejection blocks that version.
* By default, the person who encrypted the paper and the requester cannot approve it.
* Scheduled mode releases at `release_time` if approved. Manual mode also needs a release action.
* Download needs a short-lived, single-use grant. All conditions are checked again at download.
* If a download is interrupted after the server sends it, request a new grant.

## Keys

Each paper has its own data key, stored only in PostgreSQL and wrapped by a master key held outside it.
`rewrap` rotation moves a data key to the active master key. To retire a master key: add the new one,
make it active, rewrap **every** document, then remove the old one. `reencrypt` also replaces the
data key, nonce and file. Revoking a key blocks access through this application.
Losing a master key makes its papers unrecoverable, so back it up separately from the database.

## Security limits

* Release rules protect access **through this application**. A decrypted copy can still be copied,
  printed or photographed, and revocation cannot recall it.
* Anyone holding the master key, the database and the encrypted files can decrypt at any time.
  This is not cryptographic time-lock encryption.
* Release policies and approvals are ordinary database rows. A database administrator can alter them.
  Restrict database write access. The audit trigger stops ordinary updates, not a superuser or table owner,
  so run the application under a role that does not own the tables and ship logs elsewhere.
* The local key provider is for development. Use a KMS or HSM in production.
* "Multi-person" means distinct authenticated accounts. It relies on your authentication (use MFA).
* Plaintext is held in process memory and never written to disk by this module. Python cannot reliably
  erase memory, and host swap or crash dumps are outside its control.
* Account 6 keeps its own plaintext PDFs and paper source files. Remove or protect them, or this
  encryption can be bypassed.
* Server time decides release, so keep it synchronised.
