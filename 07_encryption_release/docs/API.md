# API

Base path `/api/v1/secure`. `Authorization: Bearer <JWT>` (HS256) with `sub` (user_id), `role_id`,
`institution_id`, optional `centre_id`, `permissions`, `aud`, `iss`, `exp`. Schema: `openapi.json`.

| Method and path | Permission | Body |
|---|---|---|
| POST `/documents?document_id&paper_id&exam_id&generation_id&document_hash` | `paper:encrypt` | raw `application/pdf` |
| GET `/documents/{id}` | `encryption:read` | |
| PUT `/documents/{id}/release-policy` | `release:configure` | `{mode, release_time, expiry_time, centre_ids, required_approvals?}` |
| POST `/documents/{id}/approval-requests` | `release:request` | `{policy_version}` |
| POST `/documents/{id}/approvals` | `release:approve` | `{policy_version, approve, comment?}` |
| POST `/documents/{id}/release` | `release:manual` | |
| GET `/documents/{id}/release-status` | `encryption:read` | includes approval history |
| POST `/documents/{id}/access-grants` | `paper:access` + permitted centre | |
| POST `/access-grants/{grant_id}/download` | same user and centre | returns PDF |
| POST `/documents/{id}/revocations` | `access:revoke` | `{scope: paper\|centre\|user\|key, target?, reason}` |
| POST `/documents/{id}/rotate` | `key:rotate` | `{mode: rewrap\|reencrypt}` |
| GET `/audit?encryption_id&limit&offset` | `audit:read` | events and rotation history |

`{id}` is the `encryption_id`. Times must include a timezone, for example `2027-01-10T09:30:00+05:30`.
Records are visible only within the caller's institution. Keys and nonces are never returned.

Errors: 401, 403 (permission or release condition), 404, 409 (state conflict, integrity or key failure),
413, 422, 503 (key provider misconfigured).

## File format

`"SPE1" | 12-byte nonce | ciphertext | 16-byte tag`. The additional authenticated data binds the
encryption, institution, document, paper, exam, generation and key identifiers, key version and
plaintext SHA-256, so files cannot be swapped between records.
