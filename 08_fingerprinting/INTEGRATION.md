# Integration

## 1. Mount and wire the dependencies

```python
from sealedpaper_fingerprinting import deps
from sealedpaper_fingerprinting.router import router

app.include_router(router)
app.dependency_overrides[deps.get_db] = host_get_db                # yields a SQLAlchemy 2.0 Session
app.dependency_overrides[deps.get_current_user] = fingerprint_user
app.dependency_overrides[deps.get_assignment_authorizer] = lambda: centre_is_authorised

def fingerprint_user(user=Depends(host_current_user)) -> deps.Principal:
    return deps.Principal(user_id=str(user.user_id), roles=frozenset(map_roles(user)))
    # roles used here: "admin", "investigator"

def centre_is_authorised(principal, target) -> bool:
    # target has paper_id, exam_id, centre_id, distribution_id.
    # Check your own tables that this centre is meant to receive this paper.
    ...
```

To reuse existing permission dependencies directly, override `deps.require_admin`,
`deps.require_investigator` and `deps.require_admin_or_investigator`; each must return a `Principal`.

## 2. Database

`DATABASE_URL=... alembic upgrade head` (run from this folder) creates only `fp_*` tables and records its
state in `fp_alembic_version`. No host table is created or altered. `user_id`, `centre_id`, `exam_id`,
`paper_id`, `generation_id`, `distribution_id` are stored as strings up to 64 characters **without
foreign keys**, because the host schema was not available. Add them in a host migration if types allow.

## 3. Fingerprint before encryption

```python
service = FingerprintService(session, deps.get_settings())
record, encrypted_ref, hashes = service.fingerprint_then_encrypt(
    original_pdf_bytes,
    encrypt=lambda pdf, centre_id: host_encrypt_for_centre(pdf, centre_id),
    actor=user_id, paper_id=..., exam_id=..., centre_id=...,
    distribution_id=..., generation_id=...)
```

Authorise the centre before calling the service directly; only the HTTP routes do it for you.
The encryptor receives the finished plaintext and the matching centre ID. Encrypted PDFs are rejected as
input, so encrypted files are never modified.

If encryption fails, the fingerprint is already committed: fetch the same copy with
`service.read_copy(fingerprint_id, actor)` and retry encryption. Do not generate a new one.

## 4. Operational notes

- One fingerprint exists per (paper, exam, centre, distribution). Use a new distribution_id to reissue.
- `service` methods commit the session they are given; pass a dedicated session.
- The host should confirm the uploaded original really belongs to `paper_id`.
- The HTTP `/distribute` response is plaintext: keep it on a trusted internal path.
