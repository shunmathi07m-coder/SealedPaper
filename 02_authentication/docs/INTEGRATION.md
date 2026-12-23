# Integration guide

## Protecting a module's routes

Routes in `app/modules/<name>/` already require a valid token. Add a permission to each:

```python
from fastapi import APIRouter, Depends

from app.models import User
from app.modules.auth import Perm, require_permission

router = APIRouter(prefix="/generation", tags=["Generation"])


@router.post("/run")
def run(user: User = Depends(require_permission(Perm.PAPERS_GENERATE))):
    return {"success": True, "data": {"by": str(user.user_id)}}
```

| Function | Use |
|---|---|
| `get_current_user` | Dependency returning the `User` |
| `require_authentication` | Same, named for intent |
| `require_role("investigator", ...)` | Any one of the roles |
| `require_permission("a", "b")` | All permissions. Preferred over roles |
| `permissions_required("a")` | Decorator form, placed below `@router...` |
| `get_current_principal` | `user`, `session` (has `mfa_verified`), `role`, `permissions` |
| `require_own_centre(principal, centre_id)` | Blocks a centre operator from other centres' records |
| `public` | Decorator placed below `@router...` to skip authentication |

**A route with no permission dependency is open to every signed-in user, including new ones.**
Routes added outside `app/modules/` are not guarded at all unless they use these dependencies.

Module routes that serve records to centre operators must call `require_own_centre`.

## Using the service layer

Code calling `app.services.entities` directly bypasses HTTP checks. Check permissions first and pass
`user.user_id` as the actor.

## New permissions

Add to `Perm`, then write a migration that inserts into `permissions` and `role_permissions`.

## WebSocket clients

Either send `Authorization: Bearer <access_token>` in the handshake (Unity, server clients), or for
browsers call `POST /api/v1/auth/ws-ticket` and connect within 30 seconds to
`/ws/events?channels=security&ticket=<ticket>`. A ticket works once. Query strings appear in access
logs, which is why the access token is never accepted there.

| Channel | Permission |
|---|---|
| `security` | `security_events.view` |
| `generation` | `papers.view` |
| `distribution` | `distributions.view` (never for centre operators: events are not filtered by centre) |
| `centre` | `centres.view` |

Omitting `channels` requests all four and needs all four, so **name the channels you need**.
Refusals close with 1008. An open socket is re-checked every `WS_RECHECK_SECONDS`.
The backend's `scripts/ws_listener.py` sends no token and is refused once this module is installed.

## Token flow

1. `login` returns tokens, or `mfa_required` with `mfa_token` (5 minutes).
2. For MFA, send `mfa_token` with `code` or `recovery_code` to `mfa/verify`.
3. Send `Authorization: Bearer <access_token>`.
4. On 401, call `refresh` once and **replace** the stored refresh token. If that fails, log in again.
