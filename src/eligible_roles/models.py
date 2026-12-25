"""Data shapes shared by every stage."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Level = Literal["bachelor", "master", "phd"]
Seeking = Literal["internship", "new_grad", "experienced"]


class Posting(BaseModel):
    uid: str
    source: str
    board: str
    company: str
    title: str
    url: str
    locations: list[str] = Field(default_factory=list)
    remote: bool = False
    employment_type: str = ""
    posted: date | None = None
    deadline: date | None = None
    text: str = ""

    def document(self) -> str:
        """The exact text a reader sees, and the text quotes are checked against."""
        place = "; ".join(self.locations) or "not given"
        head = f"Title: {self.title}\nCompany: {self.company}\nLocation: {place}\n"
        if self.remote:
            head += "Workplace: remote\n"
        if self.employment_type:
            head += f"Employment type: {self.employment_type}\n"
        return f"{head}\n{self.text}"


# --- What a posting asks for. Every claim carries the sentence it came from. ---


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quote: str


class DegreeClaim(Claim):
    levels: list[Level]


class GraduationClaim(Claim):
    earliest: str | None  # YYYY-MM
    latest: str | None


class ExperienceClaim(Claim):
    min_years: float


class WorkAuthClaim(Claim):
    policy: Literal["sponsors", "no_sponsorship", "citizens_only"]


class FieldClaim(Claim):
    names: list[str]
    allows_related: bool


class DurationClaim(Claim):
    min_weeks: int


class StartClaim(Claim):
    earliest: str | None  # YYYY-MM
    latest: str | None


class GpaClaim(Claim):
    minimum: float
    scale: float


class LanguageClaim(Claim):
    required: list[str]


class RemoteClaim(Claim):
    countries: list[str]  # ISO codes the remote worker must be in; empty means anywhere


class SchoolClaim(Claim):
    names: list[str]  # open only to these universities
    countries: list[str] = Field(default_factory=list)  # or only to universities in these countries


class Reading(BaseModel):
    """Hard requirements stated in one posting. None means the posting does not say."""

    model_config = ConfigDict(extra="forbid")
    degree: DegreeClaim | None = None
    graduation: GraduationClaim | None = None
    experience: ExperienceClaim | None = None
    work_auth: WorkAuthClaim | None = None
    field: FieldClaim | None = None
    duration: DurationClaim | None = None
    start: StartClaim | None = None
    gpa: GpaClaim | None = None
    language: LanguageClaim | None = None
    remote: RemoteClaim | None = None
    school: SchoolClaim | None = None


# --- Who is applying ---


class Fact(BaseModel):
    id: str
    text: str


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seeking: Seeking = "internship"
    country: str  # where you live and study, ISO code
    authorized_in: list[str]
    citizen_of: list[str]
    level: Level
    school: list[str] = Field(default_factory=list)  # your university, every way it is written
    field: str
    field_aliases: list[str] = Field(default_factory=list)
    graduates: str  # YYYY-MM
    experience_years: float = 0
    available_from: date
    available_until: date | None = None
    languages: list[str] = Field(default_factory=lambda: ["English"])
    gpa: float | None = None
    gpa_scale: float = 10
    title_include: list[str] = Field(default_factory=list)
    title_exclude: list[str] = Field(default_factory=list)
    skip_companies: list[str] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)


# --- The answer ---


class Outcome(StrEnum):
    PASS = "pass"
    ASK = "ask"
    BLOCK = "block"


class Reason(BaseModel):
    rule: str
    outcome: Outcome
    detail: str
    quote: str = ""


class Decision(BaseModel):
    outcome: Outcome
    reasons: list[Reason]

    def of(self, outcome: Outcome) -> list[Reason]:
        return [r for r in self.reasons if r.outcome is outcome]
