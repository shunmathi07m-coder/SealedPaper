# Authentication endpoints

Prefix `/api/v1/auth`. Responses use the backend envelope; the last column is `data`. Full schemas are at `/openapi.json`.
Errors: 400 failed confirmation or weak password, 401 not authenticated, 403 not permitted, 404, 409, 422 invalid input, 429 rate limited (register, login, mfa/verify, refresh, password/forgot, password/reset).

| Endpoint | Access | Request body | `data` |
|---|---|---|---|
| POST `/register` (201) | public | `username`, `email`, `full_name`, `password` | {created_at, updated_at, user_id, username, email, full_name, role_id, centre_id, status} |
| POST `/login` (200) | public | `username`, `password` | {mfa_required, mfa_token, access_token, refresh_token, token_type, expires_in} |
| POST `/mfa/verify` (200) | public | `code` (optional), `recovery_code` (optional), `mfa_token` | {mfa_required, mfa_token, access_token, refresh_token, token_type, expires_in} |
| POST `/refresh` (200) | public | `refresh_token` | {mfa_required, mfa_token, access_token, refresh_token, token_type, expires_in} |
| POST `/password/forgot` (202) | public | `email` | {message} |
| POST `/password/reset` (200) | public | `token`, `new_password` | {status} |
| GET `/me` (200) | signed in | none | {user_id, username, email, full_name, role_id, role, centre_id, permissions, mfa_enabled, session_id} |
| POST `/logout` (200) | signed in | none | {status} |
| POST `/logout-all` (200) | signed in | none | {status} |
| GET `/sessions` (200) | signed in | none | [{session_id, created_at, expires_at, ip_address, user_agent, mfa_verified}] |
| DELETE `/sessions/{session_id}` (200) | signed in | none | {status} |
| GET `/me/activity` (200) | signed in | none | [{audit_id, action, entity_type, entity_id, actor_user_id, request_id, details, created_at}] |
| POST `/password/change` (200) | signed in | `current_password`, `new_password` | {status} |
| POST `/ws-ticket` (200) | signed in | none | {ticket, expires_in} |
| POST `/mfa/enroll` (200) | signed in | `password` | {secret, otpauth_uri, qr_png_base64} |
| POST `/mfa/confirm` (200) | signed in | `code` | {recovery_codes} |
| POST `/mfa/disable` (200) | signed in | `code` (optional), `recovery_code` (optional), `password` | {status} |
| POST `/mfa/recovery-codes` (200) | signed in | `password`, `code` | {recovery_codes} |
| POST `/users/{user_id}/activate` (200) | `users.manage` | none | {status} |
| POST `/users/{user_id}/deactivate` (200) | `users.manage` | none | {status} |
| POST `/users/{user_id}/password-reset` (200) | `users.manage` | none | {reset_token} |
| POST `/users/{user_id}/mfa/reset` (200) | `users.manage` | none | {status} |
| GET `/permissions` (200) | `roles.manage` | none | [string] |
| GET `/roles/{role_id}/permissions` (200) | `roles.manage` | none | [string] |
| PUT `/roles/{role_id}/permissions` (200) | `roles.manage` | `permissions` | [string] |

## Input rules

- New passwords: 12-128 characters, at least 5 different ones, not containing the username.
- `username`: 3-64 of letters, digits, `.`, `_`, `-`. Login accepts username or email.
- `code`: 6 digits. Send exactly one of `code` or `recovery_code`.
- Recovery codes are shown once; each works once.
- Self-registered accounts are `inactive` centre operators until an administrator activates them and, if needed, changes `role_id` through `PATCH /api/v1/users/{user_id}`.
- MFA enrollment: `mfa/enroll` (show `qr_png_base64` to an authenticator app), then `mfa/confirm` with its code.
