# SealedPaper: authentication and access control

A module for the SealedPaper backend (`01_backend`). It adds `/api/v1/auth`, protects every existing
data route and the WebSocket, and adds migration `0002`. No backend file is changed or overwritten.

## Install

Set up the backend first (its README). Then copy the **contents of `overlay/`** into the backend root
(the folder containing `app/`), keeping this folder beside it. Run from the backend root with its
virtual environment active.

Linux:

```bash
cp -r ../02_authentication/overlay/. .
pip install -r requirements.txt -r ../02_authentication/requirements.txt
```

Windows (PowerShell):

```powershell
Copy-Item -Recurse -Force ..\02_authentication\overlay\* .
pip install -r requirements.txt -r ..\02_authentication\requirements.txt
```

Then, on both:

1. `python -m scripts.generate_secrets`
2. Add the variables from `.env.example` to the backend's `.env`, with the two generated secrets.
3. `alembic upgrade head`
4. `python -m scripts.create_admin`
5. `uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000`

The server refuses to start without valid secrets.

To try it, open `/docs`, call `POST /api/v1/auth/login`, press **Authorize** and paste the `access_token`.

## Database migration

`0002` adds the `auth_*`, `permissions` and `role_permissions` tables, seeds the six roles and their
permissions, and adds a trigger on `users` that ends sessions when `status` or `role_id` changes.
The `users` and `roles` table definitions are unchanged.

- Apply: `alembic upgrade head`
- Undo: `alembic downgrade 0001`. This deletes credentials, MFA data and sessions; seeded roles remain.
- If another module also added a migration on `0001`, run `alembic merge heads -m merge` once.

Users created before this module, or through `POST /api/v1/users`, have no password. A system
administrator calls `POST /api/v1/auth/users/{user_id}/password-reset` and hands them the token.

## Tests

`TEST_DATABASE_URL` must point to a disposable database whose name contains `test`.

```bash
pytest                 # backend and authentication tests
pytest tests/auth      # authentication only
```

The added root `conftest.py` creates throwaway secrets. It also leaves the guards unplugged for the
backend's own CRUD tests, which do not log in. Tests under `tests/auth` run fully protected.

## Security notes and limits

- Passwords use Argon2id. TOTP secrets are encrypted (Fernet). Recovery codes and tokens are stored as
  SHA-256 hashes of random values.
- MFA is optional per account. It is not forced for any role.
- A reused refresh token ends the session, so clients must not run two refreshes at once.
- Tokens are returned in JSON. A browser client should keep them in memory, not `localStorage`.
- Rate limiting is per process and per client IP. Behind a proxy, use uvicorn `--proxy-headers`
  with `--forwarded-allow-ips`.
- Anyone can lock a known account for `LOCKOUT_MINUTES` by failing logins.
- Registration reveals whether a username or email is taken. Set `ALLOW_SELF_REGISTRATION=false` to
  close it.
- Expired token rows are not purged automatically.
- Use HTTPS in any deployment.

Documentation is in `docs/`: endpoints, integration guide and permission matrix.
