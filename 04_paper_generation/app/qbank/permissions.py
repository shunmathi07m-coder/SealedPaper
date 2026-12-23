"""Role -> permission mapping and the FastAPI dependencies that enforce it."""
from enum import StrEnum

from fastapi import Depends

from app.integration import Principal, get_current_user
from app.qbank.errors import QBankError


class Perm(StrEnum):
    BANK_CREATE = "qbank:create"
    BANK_EDIT = "qbank:edit"            # metadata, status, archive
    BANK_READ = "qbank:read"            # all banks, any status
    BANK_READ_APPROVED = "qbank:read_approved"
    BANK_ASSIGN = "qbank:assign"
    QUESTION_WRITE = "question:write"
    ANSWER_READ = "question:read_answers"
    IMPORT = "qbank:import"
    EXPORT = "qbank:export"
    SNAPSHOT = "qbank:snapshot"


# Keys are lower-case role names from the existing roles table.
ROLE_PERMISSIONS: dict[str, frozenset[Perm]] = {
    "admin": frozenset(Perm),
    "question_author": frozenset({Perm.BANK_READ, Perm.QUESTION_WRITE, Perm.ANSWER_READ}),
    "exam_officer": frozenset({Perm.BANK_READ_APPROVED, Perm.BANK_ASSIGN}),
}


def permissions_of(user: Principal) -> frozenset[Perm]:
    return ROLE_PERMISSIONS.get(user.role_name.lower(), frozenset())


def has(user: Principal, perm: Perm) -> bool:
    return perm in permissions_of(user)


def require(*any_of: Perm):
    def dependency(user: Principal = Depends(get_current_user)) -> Principal:
        if not permissions_of(user) & set(any_of):
            raise QBankError(403, "forbidden", "You do not have permission to do this")
        return user

    return dependency


can_read = require(Perm.BANK_READ, Perm.BANK_READ_APPROVED)
