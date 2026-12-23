# Integration

1. Copy `app/qbank/`, `app/integration.py` and `app/config.py` into the backend (adjust the
   `app.` import prefix if needed).
2. In `integration.py`:
   - `Base`: import the host's declarative base.
   - `get_db`: import the host's session dependency (synchronous `Session`; an `AsyncSession`
     is not supported without changes).
   - `get_current_user`: wrap the host's auth and return `Principal`:

     ```python
     def get_current_user(user=Depends(host_current_user)) -> Principal:
         return Principal(user_id=user.user_id, role_id=user.role_id, role_name=user.role.name)
     ```
   - Never set `QB_DEV_AUTH` in the host application.
3. Match role names in `permissions.py` (`ROLE_PERMISSIONS`) to the `roles` table.
4. `app.include_router(qbank_router, prefix="/api/v1")`.
5. Migration: either run this module's `alembic upgrade head` (it keeps its own
   `alembic_version_qbank` table), or move `0001` into the host's history and set its
   `down_revision` to the current head. Back up the database first.

## Check these against the real foundation

| Assumption | If different |
|---|---|
| `users.user_id`, `exams.exam_id` | Edit the ForeignKey targets in models and migration, the stubs in `integration.py`, and `assign_exam` |
| Integer ids | For UUIDs, change the foreign key column types, schemas and `Principal` |
| No existing `question_banks` or `questions` tables | Write an ALTER migration instead of `0001` |
| Roles `admin`, `question_author`, `exam_officer` | Edit `ROLE_PERMISSIONS` |

## For other modules

- Commitment module: call `app.qbank.snapshot.build_snapshot(db, bank_id, version) -> bytes`.
- Paper generation: read `exam_question_banks.assigned_version` and build from that snapshot, so
  later edits to a bank do not change an assigned exam.
- Block public access to the database: answers are plain text there.
