# API reference

Base path `/api/v1`. Full schemas: `openapi.json`, or `/docs` on a running server.

Success: `{"success": true, "data": ..., "meta": {...}}` (`meta` on paginated lists).
Error: `{"success": false, "error": {"code", "message", "details"}}`.
Export and snapshot return raw files.

Status codes: 200, 201, 400 bad file, 401, 403, 404, 409 conflict/locked, 410 preview expired,
413 too large, 422 validation, 503 auth not connected.

## Endpoints

| Method | Path | Permission |
|---|---|---|
| POST | /question-banks | qbank:create |
| GET | /question-banks | read |
| GET | /question-banks/{id} | read |
| PATCH | /question-banks/{id} | qbank:edit |
| PUT | /question-banks/{id}/status | qbank:edit |
| DELETE | /question-banks/{id} (archives) | qbank:edit |
| GET | /question-banks/{id}/versions | qbank:read |
| POST | /question-banks/{id}/exams | qbank:assign |
| DELETE | /question-banks/{id}/exams/{exam_id} | qbank:assign |
| GET | /exams/{exam_id}/question-banks | read |
| POST | /question-banks/{id}/questions | question:write |
| GET | /question-banks/{id}/questions | read |
| GET | /questions (search all banks) | read |
| GET | /questions/{id} | read |
| PATCH | /questions/{id} | question:write |
| DELETE | /questions/{id} (archives) | question:write |
| GET | /questions/{id}/versions | qbank:read |
| POST | /question-banks/{id}/imports (preview) | qbank:import |
| POST | /question-banks/{id}/imports/{batch_id}/confirm | qbank:import |
| GET | /question-banks/{id}/export?format=json\|csv\|xlsx | qbank:export |
| GET | /question-banks/{id}/snapshot?version=N | qbank:snapshot |

"read" means `qbank:read`, or `qbank:read_approved` (approved banks and active questions only).
`correct_answer` and `explanation` appear only with `question:read_answers`.

| Role | Permissions |
|---|---|
| admin | all |
| question_author | qbank:read, question:write, question:read_answers |
| exam_officer | qbank:read_approved, qbank:assign |
| anything else | none |

## Lifecycle

`draft -> under_review -> approved`; review or approved can return to draft; any can be archived;
archived can be restored to draft. Review/approval needs at least one active question and no
drafts. Approved and archived banks are read-only.

## Questions

```json
{"question_type": "mcq", "question_text": "Which port does HTTPS use?", "topic": "Ports",
 "difficulty": "easy", "marks": "1", "negative_marks": "0.25",
 "options": [{"key": "A", "text": "80"}, {"key": "B", "text": "443"}],
 "correct_answer": ["B"], "tags": ["web"]}
```

| Type | options | correct_answer |
|---|---|---|
| mcq | 2-10 | one key in a list |
| multiple_select | 2-10 | one or more keys |
| true_false | omit | true / false |
| short_answer | omit | accepted answers (list) |
| descriptive | omit | model answer string, or null |

Filters: `q, subject, topic, difficulty, question_type, marks, exam_category, tags` (repeatable,
all must match), `status, page, page_size` (max 100).

## Import

1. Upload as multipart field `file`. The response lists every row as valid, invalid or duplicate
   with reasons, plus a `batch_id`. No questions are saved.
2. Confirm with `{"skip_invalid": false}`. If any row is not valid, you get 409 with the list;
   send `true` to import only the valid rows. Previews expire after 24 hours.

CSV/Excel columns: `question_type, question_text, subject, topic, difficulty, marks,
negative_marks, option_a ... option_j, correct_answer, explanation, tags, status`.
Separate multiple values with `|` (literal pipe `\|`, literal backslash `\\`).
Row numbers count the header as row 1.

A duplicate has the same type, question text (ignoring case and spacing) and set of options as a
non-archived question in the same bank.

CSV export prefixes `'` to cells that a spreadsheet could run as a formula; import removes it.
CSV and Excel exports re-letter custom option keys to A-J. JSON keeps them.

## Snapshot

Canonical UTF-8 JSON: sorted keys, no extra whitespace, NFC text, marks as 2-decimal strings,
questions ordered by id. The same bank and version always give the same bytes. Hash the raw
response body. It contains answers, so treat it as confidential. Status is not part of it.

Bank `version` rises on every change to bank details or questions (a bulk import counts once).
Each question has its own `version`. History tables reject UPDATE and DELETE.
