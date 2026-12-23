# SealedPaper — integrated source bundle

This bundle preserves the source and documentation from all 12 supplied ZIP modules. It is **not
yet a fully integrated or production-safe application**: several module archives contain only
standalone implementations or integration assumptions, and module 02 is missing its authentication
implementation. The table below distinguishes preserved code from functionality that is actually
wired into the backend.

## Integration status

| # | Module | Status in this bundle |
|---|---|---|
| 01 | Backend foundation | Preserved as `backend/`; FastAPI, PostgreSQL, SQLAlchemy, Alembic, REST, and WebSocket core. Its data routes are open until an authentication implementation is connected. |
| 02 | Authentication | README, API/permission docs, dependency list, and tests are preserved under `modules/02_authentication/`. **The auth application, models, routes, and migration are absent from the supplied archive.** JWT, RBAC, and MFA are therefore not implemented here. |
| 03 | Question bank | Preserved under `modules/03_question_bank/` as a standalone implementation. It assumes integer user/exam IDs and table names that conflict with the UUID-based backend foundation; it is not mounted. |
| 04 | Paper generation | Preserved under `modules/04_paper_generation/`. Includes a duplicate question-bank implementation and separate migrations; its adapter and schema are not connected to module 03 or the backend. |
| 05 | Verifiable generation | Preserved under `modules/05_verifiable_generation/`. Its service requires host-provided authentication and persistence adapters and is not connected to the paper-generation engine. |
| 06 | PDF generation | Preserved under `modules/06_pdf_generation/`. Its documented paper-engine and auth providers are assumptions; PDF generation is not called by the backend. |
| 07 | Encryption and release | Preserved under `modules/07_encryption_release/`. AES-GCM implementation is present, but its API, migrations, identity and PDF handoff are not wired to the backend. |
| 08 | Fingerprinting | Preserved under `modules/08_fingerprinting/`. PDF fingerprinting and verification code are present; the host authentication, authorisation, and distribution adapters are not connected. |
| 09 | Blockchain | Solidity, Python service, deployment scripts, and tests are preserved under `modules/09_blockchain/`. The supplied README says the contract/API integration and migration were not compiled or run; no chain transaction was made. |
| 10 | Forensics | Preserved under `modules/10_forensics/`. Its fingerprint/blockchain adapters and host auth are not connected to the other modules. |
| 11 | Frontend | Preserved under `frontend/`. It is a forensics UI whose README describes assumed auth and event contracts; those routes are not provided by the backend foundation. |
| 12 | Unity security command system | Preserved under `unity/`. The project has not been opened or compiled in Unity; its WebSocket/event and acknowledgement contracts are assumptions, not the backend's contract. |

The separately-versioned module schemas and standalone migrations have intentionally **not** been
merged or run against one database. Modules 03/04 duplicate tables and use integer IDs, while the
foundation uses UUID IDs and already defines `question_banks` and `questions`. Applying all supplied
migrations to one schema would not establish a coherent shared model.

The repository ignore rules intentionally exclude PDF files and module 06's sample paper source
directory: the generated papers include answer keys and plausible upcoming exam details. This
precaution applies even to files labelled samples. PDF/sample paper files remain in the local bundle
and can be regenerated for private development where appropriate.

## Run the backend foundation locally

Requirements: Python 3.11+, PostgreSQL 14+, and Node 20+ for the frontend. Use synthetic data only;
the backend foundation has no authentication. Bind it to loopback and do not expose it to a network.

From PowerShell in this project folder:

```powershell
Copy-Item .env.example .env
# Edit .env: set DB_USER, DB_PASSWORD, DATABASE_URL and TEST_DATABASE_URL.
docker compose -f backend\docker-compose.yml up -d
py -3.11 -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Push-Location backend
.\.venv\Scripts\python.exe -m scripts.init_db
.\.venv\Scripts\python.exe -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

Health endpoints: `http://127.0.0.1:8000/api/v1/health` and
`http://127.0.0.1:8000/api/v1/health/db`. API docs: `http://127.0.0.1:8000/docs`.
The database initialization script creates the configured database(s) and applies the foundation
migrations. The test database name must contain `test`; the backend tests truncate its tables.

The backend environment is read from `backend/.env`, not the project-root `.env`. Copy the
project-root example into `backend/.env` before initializing it:

```powershell
Copy-Item .env.example backend\.env
```

`docker compose` and a PostgreSQL server must be installed separately. If PostgreSQL is already
available, configure the URLs in `backend/.env` and skip the compose command.

## Frontend

In another PowerShell terminal:

```powershell
Copy-Item frontend\.env.example frontend\.env
Set-Location frontend
npm install
npm test
npm run dev
```

The current UI expects authentication and forensic API routes that are not mounted in the backend
foundation. It cannot complete login or investigations against this bundle until those adapters
and the missing authentication module are supplied and wired. Do not treat a running Vite server as
proof that the UI workflow is operational.

## Other modules

Each standalone module's original README and setup instructions are under `modules/`. Their
database migrations, dependency versions, authentication assumptions, and API adapters have not
been combined. In particular, do not apply their migration sets to the foundation database without
reviewing and reconciling the model conflicts first. The Unity project is under `unity/`; open it
with Unity 2022.3 LTS. The blockchain module requires a local Hardhat node or Sepolia credentials
and has not been compiled or deployed as part of this bundle.

## Verification performed for this bundle

Passed:

- Backend `/api/v1/health` smoke test: HTTP 200.
- Python `compileall` syntax check for the backend and modules 03–10.
- Frontend `npm test`: 1 test file, 3 tests passed.
- Frontend `npm run build`: TypeScript check and Vite production build passed.

Not run:

- Backend pytest suite and migrations: require PostgreSQL and a disposable `TEST_DATABASE_URL`;
  neither PostgreSQL nor Docker is installed in the execution environment.
- Full cross-module workflow, forensic integration, blockchain contract tests/deployment, and Unity
  EditMode/build tests: their documented host adapters/services are not connected or configured.

`npm install` reported 11 dependency audit findings (4 moderate, 4 high, 3 critical). The dependency
tree was not force-upgraded because doing so could introduce unverified breaking changes. Review
and resolve these findings before deployment.

Secrets and real examination content must not be placed in this repository, `.env.example`, or a
public blockchain. The supplied backend is a development foundation, not a deployment-ready system.
