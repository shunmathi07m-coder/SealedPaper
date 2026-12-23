from enum import StrEnum

from fastapi import Depends

from app.integration import Principal, get_current_user
from app.qbank.errors import QBankError


class Perm(StrEnum):
    BLUEPRINT_WRITE = "blueprint:write"
    BLUEPRINT_READ = "blueprint:read"
    GENERATE = "paper:generate"
    PAPER_READ = "paper:read"
    PAPER_ANSWERS = "paper:read_answers"


ROLE_PERMISSIONS: dict[str, frozenset[Perm]] = {
    "admin": frozenset(Perm),
    "exam_officer": frozenset({Perm.BLUEPRINT_READ, Perm.GENERATE, Perm.PAPER_READ}),
}


def has(user: Principal, perm: Perm) -> bool:
    return perm in ROLE_PERMISSIONS.get(user.role_name.lower(), frozenset())


def require(perm: Perm):
    def dependency(user: Principal = Depends(get_current_user)) -> Principal:
        if not has(user, perm):
            raise QBankError(403, "forbidden", "You do not have permission to do this")
        return user

    return dependency
