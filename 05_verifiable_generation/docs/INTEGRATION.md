# Integration

## Assumption about Account 4
No interface specification was supplied. This module assumes:

```python
seed: GenerationSeed = service.get_generation_seed(generation_id)   # .seed_id, .seed (32 bytes)
class PaperEngine:
    algorithm_version: str
    def generate(snapshot, blueprint, seed) -> list[str]      # ordered question IDs
    def conforms(snapshot, blueprint, order) -> str | None    # reason if non-conforming
```
Confirm this with Account 4. Pass their engine as `VerifiableGenerationService(..., engine=...)`.
It must be pure: no clock, database reads, unordered iteration or `random` module. Give every behaviour
change a new `algorithm_version` and keep old versions for audits (offline: `TrustAnchors.engines`).
`ReferenceEngine` expects blueprint `sections: [{section_id, count, filters}]` with equality filters.
It selects question IDs and their order only, not answer-option order.

## Host wiring
1. Implement `HostRepository` (approved snapshot, blueprint, stored generation record).
2. Wire the app:
```python
from sealedpaper_vg import api
api.install(app)
app.dependency_overrides[api.get_principal] = current_principal   # map your auth to Principal
app.dependency_overrides[api.get_service] = vg_service            # yields a service per request
```
3. Load `Settings.from_env()`. Both default dependencies fail closed.
4. Call `expire_stale_sessions()` from your scheduler.
5. Order of calls: `derive_seed` → engine uses `generate_question_order` or `get_generation_seed` →
   engine stores its generation record → `create_manifest`.

Set `Principal.exam_ids`; `None` means unrestricted. Blueprint commitment checks exam access; question-bank
commitment relies on the `vg:commit` permission. Set `release_not_before` from the exam schedule in the host
(the API accepts the caller's value).

## Database
Uses existing IDs (`user_id`, `exam_id`, `question_bank_id`, `paper_id`, `generation_id`) as strings up to
64 characters. No host table is created, altered or referenced by foreign key; add keys in a host migration
if types match. Migration branch `sealedpaper_vg` uses its own version table:
`alembic -c alembic.ini upgrade head`. Run the application with a database role that does not own the tables,
so it cannot disable the triggers.

## External VRF
Implement `IndependentRandomnessSource` (sources.py) and pass `external_source=`. `fetch(request_id)` must be
idempotent, bound to that ID, and raise `Unavailable` while pending. `verify` must use public data only.
No real provider is included. The offline CLI reports `INCOMPLETE` for external-source manifests; audit them
in Python with `TrustAnchors(external_sources=...)`.
