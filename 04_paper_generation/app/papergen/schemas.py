from decimal import Decimal
from typing import Annotated

from pydantic import Field, SecretStr, StringConstraints, model_validator

from app.qbank.models import Difficulty, QuestionType
from app.qbank.schemas import Marks, Name, NegativeMarks, Short, Strict

Percent = Annotated[int, Field(ge=0, le=100)]


def exact_counts(distribution: dict, total: int, label: str) -> dict:
    """Turn percentages into question counts; refuse to round silently."""
    if sum(distribution.values()) != 100:
        raise ValueError(f"{label} percentages must sum to 100")
    counts = {}
    for key, percent in distribution.items():
        count, remainder = divmod(percent * total, 100)
        if remainder:
            raise ValueError(f"{label} '{key}': {percent}% of {total} is not a whole number")
        counts[getattr(key, "value", key)] = count
    return counts


class Section(Strict):
    name: Short
    instructions: str = Field(default="", max_length=2000)
    question_count: int = Field(ge=1, le=500)
    marks_per_question: Marks
    question_types: list[QuestionType] = Field(default_factory=list)  # empty = any type
    negative_marks: NegativeMarks = Decimal("0")

    @model_validator(mode="after")
    def check(self):
        if self.negative_marks > self.marks_per_question:
            raise ValueError("negative_marks cannot exceed marks_per_question")
        return self


class BlueprintConfig(Strict):
    exam_id: int = Field(ge=1, le=2**31 - 1)
    question_bank_id: int = Field(ge=1, le=2**31 - 1)
    name: Name
    subject: Short
    duration_minutes: int = Field(ge=1, le=1440)
    total_marks: Decimal = Field(gt=0, le=100000, max_digits=8, decimal_places=2)
    total_questions: int = Field(ge=1, le=500)
    sections: list[Section] = Field(min_length=1, max_length=20)
    difficulty_distribution: dict[Difficulty, Percent] | None = None
    topic_distribution: dict[Annotated[str, StringConstraints(
        strip_whitespace=True, to_lower=True, min_length=1, max_length=100)], Percent] | None = None
    question_type_distribution: dict[QuestionType, Percent] | None = None

    @model_validator(mode="after")
    def consistent(self):
        count = sum(s.question_count for s in self.sections)
        if count != self.total_questions:
            raise ValueError(f"sections hold {count} questions, not {self.total_questions}")
        marks = sum(s.question_count * s.marks_per_question for s in self.sections)
        if marks != self.total_marks:
            raise ValueError(f"sections add up to {marks} marks, not {self.total_marks}")
        if len({s.name.casefold() for s in self.sections}) != len(self.sections):
            raise ValueError("section names must be unique")
        self.targets()
        return self

    def targets(self) -> dict[str, dict[str, int] | None]:
        pairs = (("difficulty", self.difficulty_distribution),
                 ("topic", self.topic_distribution),
                 ("question_type", self.question_type_distribution))
        return {label: None if value is None else exact_counts(value, self.total_questions, label)
                for label, value in pairs}


class GenerateRequest(Strict):
    count: int = Field(default=1, ge=1, le=26)
    shuffle_options: bool = True
    distinct_by: str = Field(default="arrangement", pattern="^(arrangement|selection)$")
    # Hex, at least 32 bytes. Omit for a system-generated (discarded) seed.
    seed: SecretStr | None = None
    seed_reference: str | None = Field(default=None, max_length=200)


class VerifyRequest(Strict):
    seed: SecretStr
