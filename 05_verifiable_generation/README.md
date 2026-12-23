# SealedPaper: verifiable randomness and cryptographic proof module

Lets an auditor check that a paper follows the previously committed question bank,
blueprint and randomness process.

**Read [docs/SECURITY.md](docs/SECURITY.md) first.** Local commit-reveal is **not** equivalent to an
independent public VRF and does not by itself guarantee unbiased randomness.
**Account 4's seed interface was not available**: see the assumption in [docs/INTEGRATION.md](docs/INTEGRATION.md).

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
pytest                                  # SQLite in memory; trigger tests are skipped
VG_TEST_DATABASE_URL=postgresql+psycopg://... pytest   # full suite, DISPOSABLE database
DATABASE_URL=postgresql+psycopg://... alembic upgrade head
```
The database must use UTF8 encoding.

## Verify the sample evidence (offline)

```bash
python scripts/verify_bundle.py examples/audit_bundle_valid.json      --trust examples/trust.json  # exit 0 VERIFIED
python scripts/verify_bundle.py examples/audit_bundle_tampered.json   --trust examples/trust.json  # exit 1 FAILED
python scripts/verify_bundle.py examples/audit_bundle_unreleased.json --trust examples/trust.json  # exit 2 INCOMPLETE
```
`python scripts/generate_examples.py` creates a new set with fresh keys. Sample data is synthetic.

## Demo server

Set the variables in `.env.example`, migrate, then `uvicorn scripts.dev_app:app` (OpenAPI at `/docs`).

## Workflow

1. Commit the approved bank snapshot and the blueprint.
2. Publish the server commitment (binds bank, blueprint, paper, generation, algorithm, release time).
3. An independent contributor sends a signed commitment, then reveals (`scripts/contributor.py`).
4. Derive the seed (HKDF-SHA256). Only its ID and commitment leave the service.
5. The engine generates the paper in process; the module checks it and signs a proof manifest.
6. After `release_not_before`, a second person releases the randomness for audit.
7. Verify through the API or offline. Status is `VERIFIED`, `FAILED` or `INCOMPLETE`.

## Layout

`sealedpaper_vg/` source · `migrations/` · `scripts/` · `examples/` · `docs/` · `tests/`
