# Integration

## Mount and authentication

```python
from sealedpaper_secure.main import install
from sealedpaper_secure.auth import get_principal
install(existing_app)
existing_app.dependency_overrides[get_principal] = my_dependency  # returns auth.Principal
```

Take `centre_id` from the authenticated account, never from the request.
Override `db.get_session` to share your session factory (PostgreSQL).

## Account 6 (PDF module)

Call `integration.encrypt_handoff(service, principal, pdf_service.handoff(...))`
(see `examples/with_pdf_module.py`), or POST the downloaded PDF with its metadata to `/documents`.
The hash check confirms the bytes match the supplied hash; it does not prove Account 6 produced them,
so give `paper:encrypt` only to trusted accounts.

Both modules read `SEALEDPAPER_*` variables. If they share one environment, they also share
`SEALEDPAPER_JWT_AUDIENCE` (the defaults differ), so set it to the value your auth module issues.
This module needs `role_id` and `centre_id` claims that Account 6 does not use.

## Account 8 (fingerprinting)

Encryption here protects the exact bytes supplied. For per-centre fingerprints, either encrypt each
fingerprinted copy as its own document (one `document_id` per copy, one permitted centre), or apply
the fingerprint to the decrypted bytes inside the download path by wrapping `SecureService.download`.
The second option changes the bytes after verification, so record the new hash.

## External KMS

Implement `keys.KeyProvider` (`name`, `generate_data_key`, `unwrap`, `rewrap`), pass `context` as the
KMS encryption context, and override `keys.get_key_provider`. Documents record their provider name. Moving
existing ones to a new provider needs a migration step that is not included, so choose before going live.

## Database

`alembic upgrade head` creates eight `enc_*` tables (version table `enc_alembic_version`).
No existing tables are changed.
