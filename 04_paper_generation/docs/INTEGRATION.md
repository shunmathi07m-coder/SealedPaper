# Integration

1. Install module 03 first. Copy only `app/papergen/` here into the backend; do not copy the
   bundled qbank files over your versions.
2. `app.include_router(papergen_router, prefix="/api/v1")`.
3. Auth: papergen uses the same `get_current_user` and `Principal` as module 03
   (`app/integration.py`). Never set `QB_DEV_AUTH` in production.
4. Roles are mapped in `app/papergen/permissions.py`.
5. Migration: `alembic upgrade head` (own table `alembic_version_papergen`, run after module 03),
   or move `0001` into the host history with `down_revision` set to the current head.
   It adds `exam_blueprints`, `exam_blueprint_versions`, `generated_papers`, `paper_questions`.

## Verifiable-randomness module

Either pass `seed` (32-128 bytes as hex) in the generate request, call
`service.generate(..., seed=bytes, seed_reference=str)` directly, or implement the provider:

```python
from app.papergen.seeds import get_seed_provider

class MyProvider:
    def get_seed(self, seed_reference: str) -> bytes: ...

app.dependency_overrides[get_seed_provider] = lambda: MyProvider()
```

Then clients send only `seed_reference`. The provider must return the same secret bytes for
verification. The seed must be unpredictable to anyone who should not know the paper in advance.
Reproduction needs the same algorithm version (`sp-select-1`), blueprint version and bank version.

## PDF module

Use `GET /papers/{id}` or `service.paper_content(db, paper, include_answers=False)`. Options
arrive in paper order with display `label`s.
