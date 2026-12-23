# SealedPaper: centre-specific fingerprinting and PDF watermarking

Backend module (no frontend, no PDF generation, no encryption). It marks a plaintext exam PDF per
centre and analyses suspected leaks. **It does not guarantee attribution**, and a match shows which
issued copy the material derives from, not who leaked it.

## Setup

PostgreSQL and Python 3.11+ are required. Tested only on Linux with Python 3.12; the Windows steps and
Python 3.11 have not been run.

Linux:

    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env          # fill in secret, database URL and, for dev, the tokens
    set -a; source .env; set +a
    alembic upgrade head
    SEALEDPAPER_DEV=1 uvicorn examples.dev_app:app

Windows (PowerShell):

    py -3 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    Copy-Item .env.example .env   # fill it in
    Get-Content .env | Where-Object { $_ -match '^\w+=' } | ForEach-Object { $k,$v = $_ -split '=',2; Set-Item "env:$k" $v }
    alembic upgrade head
    $env:SEALEDPAPER_DEV="1"; uvicorn examples.dev_app:app

Use a filesystem that supports hard links (ext4, NTFS) for the storage directory.

## Commands

    pytest                                        # SQLite; about 4-5 minutes
    TEST_DATABASE_URL=postgresql+psycopg://... pytest   # DISPOSABLE database: tables are dropped
    python -m experiments.run_experiments --fresh # full evaluation; roughly half an hour on one core
    python -m examples.make_samples               # regenerate samples

## API (prefix /fingerprinting)

| Method and path | Role | Purpose |
|---|---|---|
| POST /fingerprints | admin | Generate a centre fingerprint |
| POST /fingerprints/{id}/apply | admin | Apply to an uploaded original (multipart `file`, optional `config`) |
| POST /distribute | admin | Generate and apply in one call |
| GET /fingerprints/{id} | admin, investigator | Retrieve assignment |
| GET /fingerprints/{id}/copy | admin | Re-download the stored copy |
| GET /examinations/{exam_id}/fingerprints | admin, investigator | List by examination |
| GET /centres/{centre_id}/fingerprints | admin, investigator | List by centre |
| POST /verifications | investigator | Verify a suspected PDF (optional paper_id/exam_id filter) |
| GET /verifications/{report_id} | investigator | Retrieve a report |
| POST /compare | investigator | Look up a token, fingerprint code or tracking code |

Example:

    curl -H "Authorization: Bearer $DEV_ADMIN_TOKEN" -F file=@examples/samples/sample_original.pdf \
         -F paper_id=P1 -F exam_id=E1 -F centre_id=C1 -o c1.pdf localhost:8000/fingerprinting/distribute
    curl -H "Authorization: Bearer $DEV_INVESTIGATOR_TOKEN" -F file=@c1.pdf \
         localhost:8000/fingerprinting/verifications

Example reports are in `examples/samples/report_*.json`.

`config` is JSON: `visible`, `placement` (footer, header, left_margin, right_margin, diagonal),
`visible_opacity`, `font_size`, `label`, `show_centre_id` (default false), `forensic`,
`forensic_opacity` (0.08-0.22), `hidden_text`, `metadata`. Margin placements move to a free margin
when the requested one holds content. Diagonal crosses the content (opacity capped at 0.15).
Detection was evaluated with the default configuration only. At the default opacity (0.13) the dot pattern
is plainly visible as a light grey texture: text stays readable, but it is not hidden. Print a sample and
approve it before use; lowering `forensic_opacity` needs a fresh evaluation.

## Method

1. **HMAC-SHA256 token** (random code, no centre ID) in PDF keywords and invisible page text.
2. **Printed tracking code**: random, separate from the token; weak evidence because it is copyable.
3. **Dot pattern**: a keyed (HMAC + SHAKE-256) faint dot per 8 pt cell on every page. Detection is
   OpenCV normalised cross-correlation against every registered pattern, over small scale, skew and
   translation ranges, compared with 16 unregistered decoy patterns. A hit needs score >= 0.07,
   z >= 6 and separation from the next candidate >= 0.5.
4. **SHA-256** of each issued copy, for exact matches and modification detection.

These are standard techniques (keyed pseudo-random patterns and correlation detection), not a new
cryptographic scheme. Confidence is a heuristic defined in `verification.CONFIDENCE_METHOD` and
repeated in every report. It is not a probability.

Outcomes: `attributed`, `weak_lead`, `conflict`, `unknown_fingerprint`, `inconclusive`.
Only the first two name a centre.

## Capability status

Measured numbers are in `experiments/results/RESULTS.md`.

**Implemented and tested:** compression, metadata removal, page extraction and reordering, viewer-level
crop, image conversion (72-150 dpi), raster crop up to 15% per side.

**Limited conditions only:**
- Print-and-scan: passed software simulations only (blur, noise, tone, skew, small scale error).
  No physical printer or scanner was used. Test with your own hardware before relying on it.
- Cropping: a 22% raster crop failed. Margin of translation searched is about 120 pt.
- Background cleanup: attributed 4 of 8. Plain text pages lose the pattern; some shaded areas keep it.
- Splicing two copies is reported as a conflict, but only if the differing pages are among those sampled
  (`FINGERPRINT_MAX_RASTER_PAGES`). Averaging two copies was inconclusive.

**Not supported:** camera photographs, perspective distortion, 90/180 degree rotation, image-file
(non-PDF) uploads, retyped or OCR-reconstructed papers. The pattern is a removable vector layer in an
unflattened PDF, so a skilled editor can delete it.

**Future research:** registration marks for perspective and rotation correction, content-adaptive or
glyph-spacing watermarks that survive cleanup, collusion-resistant codes (for example Tardos codes),
physical print/scan/photo trials, and calibration of scores on a large labelled corpus.

**Test coverage limits:** experiments used 8 centres, two synthetic A4 layouts and 4 targets per layout.
Real papers (colour, watermarked stationery, dense diagrams, other sizes) need their own evaluation.

**Scale:** verification took about 2-15 s with 8 centres on one core, and grows roughly linearly with the
number of candidates. For large deployments pass `paper_id`/`exam_id` and run verification in a worker
queue. PyMuPDF work is serialised per process; scale with more processes.

## Security

- Dependencies fail closed (503) until the host wires authentication and centre authorisation.
- Attribution tables hold the centre mapping in plain columns: restrict database roles, encrypt at rest
  and keep backups protected. Audit rows are not tamper-proof; ship logs to append-only storage.
- Originals and copies are stored **unencrypted** in separate directories under server-chosen names.
  Put them on an encrypted, access-controlled volume and apply a retention policy.
- Uploads are limited by size, pages, page dimensions and image pixels; suspect files are not stored.
  Also set a request-body limit at the reverse proxy, and isolate the verifier process, since a PDF
  parser handles untrusted input.
- The secret protects both token authenticity and pattern derivation. Rotation is not implemented.

## Licence note

PyMuPDF is dual licensed (AGPL or commercial). Check that this is acceptable before deployment.
