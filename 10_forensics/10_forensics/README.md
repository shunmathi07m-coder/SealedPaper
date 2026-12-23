# SealedPaper: Forensic Leak Detection and Investigation

Backend module (no frontend). It preserves uploaded evidence, analyses it, calls your
fingerprint and blockchain modules, scores the evidence and produces PDF reports.

## Verification status (read first)
| Part | Status |
|---|---|
| Upload, evidence store, analysis (pypdf backend), scoring, reports, permissions, activity chain | Tested (Python 3.12) |
| FastAPI layer, SQLAlchemy repository, PyMuPDF backend | Byte-compiled only. Their 3 tests were skipped: packages unavailable at build time |
| PostgreSQL migration, Web3.py checker | Never executed |
| Account 8 / Account 9 integration | Not available at build time. You must write two small adapters |

Run the full suite after installing requirements, then test against a staging database.
Version ranges in requirements.txt are not a tested lock file.

## Linux setup
    python3.11 -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env                       # edit it
    psql "postgresql://ADMIN@localhost/sealedpaper" -f migrations/001_forensics.up.sql
    set -a; . ./.env; set +a
    pytest
    uvicorn forensics.api.app:create_app --factory

## Windows setup (PowerShell)
    py -3.11 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    Copy-Item .env.example .env                # edit it
    psql "postgresql://ADMIN@localhost/sealedpaper" -f migrations/001_forensics.up.sql
    Get-Content .env | Where-Object {$_ -match '^\w+=.'} | ForEach-Object {
      $k,$v = $_ -split '=',2; Set-Item "env:$k" $v }
    pytest
    uvicorn forensics.api.app:create_app --factory

Interactive API docs are served at `/docs`.

## Security notes for deployment
- Run migrations as an owner role. Give the application role only SELECT and INSERT, plus
  UPDATE on forensic_investigations, and USAGE on the sequences. An owner can disable triggers.
- Put the storage root on encrypted, access-restricted storage. File mode 0400 is weak on
  Windows and does not stop an administrator anywhere; use WORM storage for real evidence.
- The activity hash chain detects edits, but not removal of the newest entries or a full
  rewrite. Anchor the latest entry hash externally (for example with Account 9).
- Enforce TLS, a request body limit at the reverse proxy and malware scanning there.
- Parsers handle hostile files; run the service in a sandboxed, unprivileged container.

## Known limits
- Analysis runs inside the request. An interrupted process can leave status ANALYZING,
  which an administrator must reset to FAILED.
- Any user with the investigator role can access every investigation; add exam scoping if needed.
- No OCR text comparison, and no image-watermark recognition. Cropping, recompression and
  print-scan findings for images are uncalibrated heuristics.
- Page order comparison needs a text layer. Rasterised copies cannot be compared that way.

Samples: `samples/` (regenerate with `python -m scripts.make_samples`, needs pdftoppm).
