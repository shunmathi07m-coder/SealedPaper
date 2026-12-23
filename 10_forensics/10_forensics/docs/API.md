# API (prefix /forensics)

I = investigator, A = auditor.

| Method and path | Purpose | Roles |
|---|---|---|
| POST /investigations (multipart `file`) | Upload evidence, returns IDs and SHA-256 | I |
| GET /investigations?limit&offset | Investigation history | I, A |
| POST /investigations/{id}/analyse | Run forensic analysis | I |
| GET /investigations/{id}/status | Status, outcome, score | I, A |
| GET /investigations/{id}/evidence | Evidence metadata | I, A |
| GET /investigations/{id}/fingerprint | Fingerprint verification results | I, A |
| POST /investigations/{id}/blockchain | Re-query chain records (stored findings unchanged) | I |
| GET /investigations/{id}/findings | Latest findings | I, A |
| GET /investigations/{id}/activity | Activity history and chain check | I, A |
| POST /investigations/{id}/review `{"note": "..."}` | Record investigator review | I |
| POST /investigations/{id}/reports | Generate PDF report | I |
| GET /reports/{report_id} | Download report (hash verified, logged) | I, A |

Errors: 401 unauthenticated, 403 role, 404 unknown ID, 409 state or integrity conflict,
413 too large, 422 invalid upload or input.

Accepted: PDF, PNG, JPEG, TIFF; 25 MiB and 200 pages or frames by default.
Only the first frame of a multi-page TIFF is analysed by the image checks.

Example:

    curl -H "Authorization: Bearer $TOKEN" -F "file=@suspect.pdf" \
      http://localhost:8000/forensics/investigations
