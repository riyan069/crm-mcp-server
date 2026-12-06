"""Input validation with pydantic.

Every tool builds one of these models from its arguments *before* touching the
database. If the data is bad, pydantic raises a ValidationError and the server
turns it into a short, readable message (see server.py: `friendly_errors`).

Think of these like DTOs with @Valid annotations in Spring Boot.
"""

import math
import re
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

# The only allowed deal stages, in pipeline order.
STAGES = ("New", "Contacted", "Qualified", "Proposal", "Won", "Lost")
Stage = Literal["New", "Contacted", "Qualified", "Proposal", "Won", "Lost"]

# Result-size caps: an AI client should never be able to pull the whole database.
MAX_LIMIT = 50
DEFAULT_LIMIT = 10

# A deliberately simple email check (one @, no spaces, a dot in the domain).
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(max_length=254)
    company: Optional[str] = Field(default=None, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=30)

    @field_validator("name", "company", "phone", mode="before")
    @classmethod
    def _strip(cls, v):
        # Trim whitespace; treat empty strings as "not provided".
        if isinstance(v, str):
            v = v.strip()
            return v or None
        return v

    @field_validator("name")
    @classmethod
    def _name_required(cls, v):
        if not v:
            raise ValueError("name must not be empty")
        return v

    @field_validator("email", mode="before")
    @classmethod
    def _email_ok(cls, v):
        if not isinstance(v, str) or not _EMAIL_RE.match(v.strip()):
            raise ValueError("email must look like name@example.com")
        return v.strip().lower()  # store lowercase so duplicates are detected


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=100)
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)

    @field_validator("query")
    @classmethod
    def _strip_query(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("query must not be empty")
        return v


class DealIn(BaseModel):
    contact_id: int = Field(gt=0)
    title: str = Field(min_length=1, max_length=150)
    value: float = Field(ge=0, le=1_000_000_000)
    stage: Stage = "New"

    @field_validator("title")
    @classmethod
    def _strip_title(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("title must not be empty")
        return v

    @field_validator("value")
    @classmethod
    def _finite(cls, v):
        if not math.isfinite(v):
            raise ValueError("value must be a finite number")
        return round(v, 2)


class StageMoveIn(BaseModel):
    deal_id: int = Field(gt=0)
    stage: Stage


class NoteIn(BaseModel):
    contact_id: Optional[int] = Field(default=None, gt=0)
    deal_id: Optional[int] = Field(default=None, gt=0)
    text: str = Field(min_length=1, max_length=2000)

    @field_validator("text")
    @classmethod
    def _strip_text(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("text must not be empty")
        return v

    @model_validator(mode="after")
    def _exactly_one_target(self):
        if (self.contact_id is None) == (self.deal_id is None):
            raise ValueError("provide exactly one of contact_id or deal_id")
        return self


def _parse_iso_date(v: str) -> str:
    try:
        return date.fromisoformat(v.strip()).isoformat()
    except (ValueError, AttributeError):
        raise ValueError("date must be in YYYY-MM-DD format, e.g. 2026-12-31")


class TaskIn(BaseModel):
    contact_id: int = Field(gt=0)
    title: str = Field(min_length=1, max_length=150)
    due_date: str

    @field_validator("title")
    @classmethod
    def _strip_title(cls, v):
        v = v.strip()
        if not v:
            raise ValueError("title must not be empty")
        return v

    @field_validator("due_date")
    @classmethod
    def _date_ok(cls, v):
        return _parse_iso_date(v)


class TasksDueIn(BaseModel):
    date: Optional[str] = None
    limit: int = Field(default=DEFAULT_LIMIT * 2, ge=1, le=MAX_LIMIT)

    @field_validator("date")
    @classmethod
    def _date_ok(cls, v):
        return None if v is None else _parse_iso_date(v)


class StaleDealsIn(BaseModel):
    days: int = Field(default=14, ge=1, le=365)
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
