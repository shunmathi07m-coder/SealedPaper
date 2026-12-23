from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import (
    BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator,
)

from app.qbank.models import BankStatus, Difficulty, QuestionStatus, QuestionType

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20000)]
Marks = Annotated[Decimal, Field(gt=0, le=1000, max_digits=6, decimal_places=2)]
NegativeMarks = Annotated[Decimal, Field(ge=0, le=1000, max_digits=6, decimal_places=2)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def no_null_characters(cls, data: Any) -> Any:
        def scan(value: Any) -> None:
            if isinstance(value, str) and "\x00" in value:
                raise ValueError("null characters are not allowed")
            if isinstance(value, (list, dict)):
                for item in value.values() if isinstance(value, dict) else value:
                    scan(item)

        scan(data)
        return data


def _no_nulls(model: BaseModel, nullable: set[str]) -> None:
    bad = [f for f in model.model_fields_set if f not in nullable and getattr(model, f) is None]
    if bad:
        raise ValueError(f"fields cannot be null: {', '.join(sorted(bad))}")


class BankCreate(Strict):
    name: Name
    subject: Short
    exam_category: Short
    description: str = Field(default="", max_length=5000)
    academic_level: Short


class BankUpdate(Strict):
    name: Name | None = None
    subject: Short | None = None
    exam_category: Short | None = None
    description: str | None = Field(default=None, max_length=5000)
    academic_level: Short | None = None

    @model_validator(mode="after")
    def check(self):
        _no_nulls(self, set())
        if not self.model_fields_set:
            raise ValueError("provide at least one field to update")
        return self


class StatusChange(Strict):
    status: BankStatus


class BankOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    question_bank_id: int
    name: str
    subject: str
    exam_category: str
    description: str
    academic_level: str
    version: int
    status: BankStatus
    created_by: int
    created_at: datetime
    updated_at: datetime


class Option(Strict):
    key: Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True,
                                          pattern=r"^[A-Za-z0-9]{1,5}$")]
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class QuestionInput(Strict):
    """A complete question. Type-specific rules are enforced here for API and imports alike."""

    question_type: QuestionType
    question_text: LongText
    subject: Short | None = None  # defaults to the bank's subject
    topic: Short
    difficulty: Difficulty
    marks: Marks
    negative_marks: NegativeMarks = Decimal("0")
    options: list[Option] = Field(default_factory=list, max_length=10)
    correct_answer: Any = None
    explanation: str | None = Field(default=None, max_length=10000)
    tags: list[str] = Field(default_factory=list, max_length=20)
    status: QuestionStatus = QuestionStatus.ACTIVE

    @field_validator("tags")
    @classmethod
    def normalise_tags(cls, tags: list[str]) -> list[str]:
        cleaned = sorted({t.strip().lower() for t in tags if t.strip()})
        if any(len(t) > 50 for t in cleaned):
            raise ValueError("each tag must be at most 50 characters")
        return cleaned

    @model_validator(mode="after")
    def check_by_type(self):
        if self.negative_marks > self.marks:
            raise ValueError("negative_marks cannot exceed marks")
        if self.status == QuestionStatus.ARCHIVED:
            raise ValueError("use DELETE to archive a question")
        kind, answer = self.question_type, self.correct_answer

        if kind in (QuestionType.MCQ, QuestionType.MULTIPLE_SELECT):
            keys = [o.key for o in self.options]
            if len(keys) < 2:
                raise ValueError("at least two options are required")
            if len(set(keys)) != len(keys):
                raise ValueError("option keys must be unique")
            if len({o.text.casefold() for o in self.options}) != len(keys):
                raise ValueError("option texts must be unique")
            answers = [answer] if isinstance(answer, str) else answer
            if not isinstance(answers, list) or not all(isinstance(a, str) for a in answers):
                raise ValueError("correct_answer must be a list of option keys")
            answers = sorted({a.strip().upper() for a in answers})
            if not answers or not set(answers) <= set(keys):
                raise ValueError("correct_answer must refer to existing option keys")
            if kind == QuestionType.MCQ and len(answers) != 1:
                raise ValueError("an MCQ needs exactly one correct answer")
            self.correct_answer = answers
            return self

        if kind == QuestionType.TRUE_FALSE:
            if isinstance(answer, str) and answer.strip().lower() in ("true", "false"):
                answer = answer.strip().lower() == "true"
            if not isinstance(answer, bool):
                raise ValueError("correct_answer must be true or false")
            if self.options and [o.text.lower() for o in self.options] != ["true", "false"]:
                raise ValueError("omit options for true_false questions")
            self.options = [Option(key="A", text="True"), Option(key="B", text="False")]
            self.correct_answer = answer
            return self

        if self.options:
            raise ValueError(f"{kind.value} questions cannot have options")
        if kind == QuestionType.SHORT_ANSWER:
            answers = [answer] if isinstance(answer, str) else answer
            if (not isinstance(answers, list) or not answers
                    or not all(isinstance(a, str) and a.strip() for a in answers)):
                raise ValueError("correct_answer must be one or more accepted answers")
            self.correct_answer = [a.strip() for a in answers]
        elif answer is not None and not isinstance(answer, str):
            raise ValueError("correct_answer must be a model answer string or null")
        return self


class QuestionUpdate(Strict):
    question_type: QuestionType | None = None
    question_text: LongText | None = None
    subject: Short | None = None
    topic: Short | None = None
    difficulty: Difficulty | None = None
    marks: Marks | None = None
    negative_marks: NegativeMarks | None = None
    options: list[Option] | None = None
    correct_answer: Any = None
    explanation: str | None = None
    tags: list[str] | None = None
    status: QuestionStatus | None = None

    @model_validator(mode="after")
    def check(self):
        _no_nulls(self, {"correct_answer", "explanation"})
        if not self.model_fields_set:
            raise ValueError("provide at least one field to update")
        return self


class QuestionOut(BaseModel):
    """Safe for any authorised reader: no answer and no explanation."""

    model_config = ConfigDict(from_attributes=True)

    question_id: int
    question_bank_id: int
    question_text: str
    question_type: QuestionType
    subject: str
    topic: str
    difficulty: Difficulty
    marks: Decimal
    negative_marks: Decimal
    options: list[dict[str, str]]
    tags: list[str]
    status: QuestionStatus
    version: int
    created_at: datetime
    updated_at: datetime


class QuestionWithAnswerOut(QuestionOut):
    correct_answer: Any
    explanation: str | None


class Assignment(Strict):
    exam_id: int


class ImportConfirm(Strict):
    skip_invalid: bool = False
