# Integration

## Account 8 (fingerprint)
Implement `forensics.ports.FingerprintVerifier` as a thin wrapper:

    class Adapter:
        def verify(self, file_path, media_type) -> FingerprintResult: ...
        def find_assignments(self, fingerprint_id) -> list[Assignment]: ...

- `performed=False` if detection could not run (never return an empty "performed" result).
- `quality` is 0..1. `authenticated=True` only if the payload was cryptographically checked;
  False only if that check failed; None if not applicable.
- `Assignment` carries paper, centre, exam and generation IDs, the registered file hash,
  per-page text hashes (`forensics.pdf_backend.text_hash`, from the same PDF backend),
  page sizes, distribution consistency (None if unknown) and the `Commitment` hashes.

## Account 9 (blockchain)
    class Adapter:
        def get_record(self, record_type, reference_id) -> ChainRecord | None: ...

Return None only when no record exists; raise on connection errors. `record_type` is one of
`forensics.domain.RECORD_TYPES`. Send one `security_event` Commitment per event_id.
Hashes must use the same canonical manifest serialisation that was committed. This module
compares supplied manifest hashes; it does not rebuild manifests from your tables. It also
cannot detect on-chain events that are absent from the supplied list.

## Authentication
    def auth_provider(authorization_header: str | None) -> Principal | None:
        user = your_existing_auth(authorization_header)
        return user and Principal(str(user.id), frozenset(user.roles))

Roles used: `investigator` (all operations), `auditor` (read and download).

## Mounting in an existing app
    app.include_router(build_router(service, your_current_principal_dependency))
Also register an exception handler for `ForensicsError` (see `create_app`).

## Database
Only `forensic_*` tables are created. Existing IDs are stored as VARCHAR without foreign
keys, because the existing schema was not provided. Add constraints where types match.
