# API (prefix `/vg/v1`; schema in openapi.json, which also lists the dev-only `/dev` route)

| Method and path | Permission | Body |
|---|---|---|
| POST /question-bank-commitments | vg:commit | question_bank_id, version |
| POST /blueprint-commitments | vg:commit | blueprint_id, version |
| POST /randomness/sessions | vg:generate | exam_id, paper_id, generation_id, bank_commitment_id, blueprint_commitment_id, release_not_before |
| GET /randomness/sessions/{id} | vg:read | |
| POST /randomness/sessions/{id}/contributions | vg:contribute | commitment, signature |
| POST /randomness/sessions/{id}/reveal | vg:contribute | entropy (32–64 bytes, lowercase hex) |
| POST /randomness/sessions/{id}/seed | vg:generate | |
| POST /generations/{id}/manifest | vg:generate | |
| GET /generations/{id}/manifest | vg:audit | |
| GET /public/manifests/{id} | none | redacted until audit release |
| POST /randomness/sessions/{id}/audit-release | vg:audit-release | |
| GET /generations/{id}/audit-bundle | vg:audit | only after release |
| POST /generations/{id}/verify | vg:audit | expected_manifest_hash (optional) |
| GET /verification-reports/{id} | vg:audit | |

Errors are `{"error": code, "message": text}`: 400 (invalid_reveal, invalid_signature, invalid_generation,
blueprint_unsatisfiable), 401, 403, 404, 409 (content_changed_after_commitment, question_bank_modified,
blueprint_modified, invalid_state, session_open, duplicate_generation, duplicate_seed, attempt_limit),
422 (input is not echoed), 503 (vrf_not_configured).

Rules: the contributor differs from the session creator; the audit releaser differs from the creator;
exam access is checked through `Principal.can_access_exam`.

## Byte formats (for independent implementations)

All hashes are SHA-256 over RFC 8785 canonical JSON; the exact objects are in `sealedpaper_vg/crypto.py`.
The known-answer seed vector is in `tests/test_core.py`. `manifest_hash` covers every manifest field except itself.
Signatures are Ed25519: the server signs the 32 raw bytes of `manifest_hash`.
