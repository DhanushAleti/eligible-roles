"""A claim needs a quote that is really in the posting and really says it."""

import pytest

from eligible_roles.evidence import check, quoted
from eligible_roles.models import (
    DurationClaim,
    ExperienceClaim,
    FieldClaim,
    GraduationClaim,
    LanguageClaim,
    Reading,
    RemoteClaim,
    SchoolClaim,
    StartClaim,
    WorkAuthClaim,
)

DOC = """Title: Data Intern
Location: Berlin
- Bachelor’s students graduating between Dec 2027 – Aug 2028
- 2+ years of  experience with SQL
- Minimum six months
- Computer Science, Physics or related
- We don't sponsor visas.
- You speak German.
- Fully remote within Germany
- Enrolled at a US university
- Email us if you study at a university
- Internships run in Winter, Spring or Summer 2027
- 3+ months of lab experience
"""


def test_quote_survives_typography_but_not_paraphrase() -> None:
    assert quoted("Bachelor's students graduating between Dec 2027 - Aug 2028", DOC)
    assert quoted("2+ years of experience with SQL", DOC)
    assert not quoted("Undergraduates finishing between Dec 2027 and Aug 2028", DOC)
    assert not quoted("", DOC)
    assert not quoted("SQL", DOC)  # too short to prove anything


GRAD = "Bachelor's students graduating between Dec 2027 - Aug 2028"
OK = [
    ("graduation", GraduationClaim(quote=GRAD, earliest="2027-12", latest="2028-08")),
    ("experience", ExperienceClaim(quote="2+ years of experience", min_years=2)),
    ("duration", DurationClaim(quote="Minimum six months", min_weeks=26)),
    ("work_auth", WorkAuthClaim(quote="We don't sponsor visas", policy="no_sponsorship")),
    ("language", LanguageClaim(quote="You speak German", required=["German"])),
    ("remote", RemoteClaim(quote="Fully remote within Germany", countries=["DE"])),
    ("school", SchoolClaim(quote="Enrolled at a US university", names=[], countries=["US"])),
    # Winter 2027 starts in December 2026, a year the quote never shows.
    (
        "start",
        StartClaim(quote="Winter, Spring or Summer 2027", earliest="2026-12", latest="2027-08"),
    ),
    ("experience", ExperienceClaim(quote="3+ months of lab experience", min_years=0.25)),
]
WRONG = [
    ("graduation", GraduationClaim(quote=GRAD, earliest="2026-12", latest="2028-08")),
    ("experience", ExperienceClaim(quote="2+ years of experience", min_years=5)),
    ("experience", ExperienceClaim(quote="5+ years of experience", min_years=5)),
    ("duration", DurationClaim(quote="Minimum six months", min_weeks=12)),
    ("work_auth", WorkAuthClaim(quote="We don't sponsor visas", policy="citizens_only")),
    ("work_auth", WorkAuthClaim(quote="You speak German", policy="no_sponsorship")),
    ("language", LanguageClaim(quote="You speak German", required=["French"])),
    ("remote", RemoteClaim(quote="Fully remote within Germany", countries=[])),
    ("remote", RemoteClaim(quote="Fully remote within Germany", countries=["IN"])),
    ("school", SchoolClaim(quote="Enrolled at a US university", names=[], countries=["IN"])),
    ("start", StartClaim(quote="Winter, Spring or Summer 2027", earliest="2026-05", latest=None)),
    ("school", SchoolClaim(quote="Email us if you study", names=[], countries=["US"])),
]


@pytest.mark.parametrize(("name", "claim"), OK)
def test_supported_claims_are_kept(name: str, claim: object) -> None:
    kept, doubts = check(Reading.model_validate({name: claim}), DOC)
    assert getattr(kept, name) == claim
    assert doubts == {}


@pytest.mark.parametrize(("name", "claim"), WRONG)
def test_unsupported_claims_are_dropped_and_reported(name: str, claim: object) -> None:
    kept, doubts = check(Reading.model_validate({name: claim}), DOC)
    assert getattr(kept, name) is None
    assert list(doubts) == [name]


def test_invented_fields_of_study_are_removed_one_by_one() -> None:
    claim = FieldClaim(
        quote="Computer Science, Physics or related",
        names=["Physics", "Biology"],
        allows_related=True,
    )
    kept, doubts = check(Reading(field=claim), DOC)
    assert kept.field and kept.field.names == ["Physics"]
    assert doubts == {}
