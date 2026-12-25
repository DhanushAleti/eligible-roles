"""The eligibility decision is plain code, so every rule is pinned here."""

import pytest
from conftest import posting

from eligible_roles.gate import decide
from eligible_roles.models import (
    DegreeClaim,
    DurationClaim,
    ExperienceClaim,
    FieldClaim,
    GpaClaim,
    GraduationClaim,
    LanguageClaim,
    Outcome,
    Profile,
    Reading,
    RemoteClaim,
    SchoolClaim,
    StartClaim,
    WorkAuthClaim,
)

PASS, ASK, BLOCK = Outcome.PASS, Outcome.ASK, Outcome.BLOCK


def outcome(me: Profile, reading: Reading, rule: str, **kw: object) -> Outcome | None:
    found = [r.outcome for r in decide(posting(**kw), reading, me).reasons if r.rule == rule]
    return found[0] if found else None


def test_home_country_role_with_nothing_stated_passes(me: Profile) -> None:
    assert decide(posting(), Reading(), me).outcome is PASS


@pytest.mark.parametrize(
    ("levels", "want"),
    [(["bachelor", "master"], PASS), (["phd"], BLOCK), (["master", "phd"], BLOCK)],
)
def test_degree(me: Profile, levels: list, want: Outcome) -> None:
    assert outcome(me, Reading(degree=DegreeClaim(quote="q", levels=levels)), "degree") is want


@pytest.mark.parametrize(
    ("earliest", "latest", "want"),
    [
        ("2027-12", "2028-08", PASS),
        ("2028-05", "2028-05", PASS),  # both ends count
        (None, "2027-12", BLOCK),
        ("2028-06", None, BLOCK),
        (None, None, ASK),
    ],
)
def test_graduation(me: Profile, earliest: str, latest: str, want: Outcome) -> None:
    claim = GraduationClaim(quote="q", earliest=earliest, latest=latest)
    assert outcome(me, Reading(graduation=claim), "graduation") is want


@pytest.mark.parametrize(
    ("quote", "earliest", "latest", "want"),
    [
        ("graduating in 2027 and early 2028", "2027-01", "2028-03", ASK),
        ("graduating by March 2028", None, "2028-03", BLOCK),
        ("a Spring 2027 graduate", "2027-03", "2027-06", BLOCK),
        ("graduating from late 2028", "2028-08", None, ASK),
        ("graduating from late 2028", "2028-09", None, BLOCK),
    ],
)
def test_a_vague_graduation_date_just_missed_is_a_question(
    me: Profile, quote: str, earliest: str, latest: str, want: Outcome
) -> None:
    claim = GraduationClaim(quote=quote, earliest=earliest, latest=latest)
    assert outcome(me, Reading(graduation=claim), "graduation") is want


@pytest.mark.parametrize(("years", "want"), [(0, PASS), (1, ASK), (2, BLOCK), (5, BLOCK)])
def test_experience(me: Profile, years: float, want: Outcome) -> None:
    claim = ExperienceClaim(quote="q", min_years=years)
    assert outcome(me, Reading(experience=claim), "experience") is want


ABROAD = {"locations": ["London, United Kingdom"]}


@pytest.mark.parametrize(
    ("policy", "where", "want"),
    [
        ("no_sponsorship", {}, PASS),  # irrelevant at home
        ("no_sponsorship", ABROAD, BLOCK),
        ("sponsors", ABROAD, PASS),
        ("citizens_only", ABROAD, BLOCK),
        (None, ABROAD, ASK),  # silence about visas is a question, never a yes
        ("no_sponsorship", {"locations": ["London, UK", "Bengaluru, India"]}, PASS),
        (None, {"locations": ["Atlantis"]}, ASK),
        (None, {"locations": []}, ASK),
    ],
)
def test_work_authorization(me: Profile, policy: str, where: dict, want: Outcome) -> None:
    claim = WorkAuthClaim(quote="q", policy=policy) if policy else None
    assert outcome(me, Reading(work_auth=claim), "work authorization", **where) is want


@pytest.mark.parametrize(("countries", "want"), [([], PASS), (["IN", "SG"], PASS), (["US"], ASK)])
def test_remote_scope(me: Profile, countries: list, want: Outcome) -> None:
    reading = Reading(remote=RemoteClaim(quote="q", countries=countries))
    where = {"locations": ["Remote"], "remote": True}
    assert outcome(me, reading, "work authorization", **where) is want


def test_remote_in_another_country_without_sponsorship_blocks(me: Profile) -> None:
    reading = Reading(
        remote=RemoteClaim(quote="q", countries=["US"]),
        work_auth=WorkAuthClaim(quote="w", policy="no_sponsorship"),
    )
    where = {"locations": ["Remote - US"], "remote": True}
    assert outcome(me, reading, "work authorization", **where) is BLOCK


@pytest.mark.parametrize(
    ("names", "related", "want"),
    [
        (["Computer Science", "Chemical Engineering"], False, PASS),
        (["any STEM field"], False, PASS),
        (["Engineering"], False, PASS),
        (["Computer Science"], True, ASK),
        (["Computer Science"], False, BLOCK),
        # "Electrical Engineering" contains the alias "engineering" but is a different degree.
        (["Electrical Engineering"], False, BLOCK),
    ],
)
def test_field(me: Profile, names: list, related: bool, want: Outcome) -> None:
    claim = FieldClaim(quote="q", names=names, allows_related=related)
    assert outcome(me, Reading(field=claim), "field of study") is want


@pytest.mark.parametrize(("weeks", "want"), [(8, PASS), (12, ASK), (26, BLOCK)])
def test_duration_against_a_ten_week_window(me: Profile, weeks: int, want: Outcome) -> None:
    claim = DurationClaim(quote="q", min_weeks=weeks)
    assert outcome(me, Reading(duration=claim), "duration") is want


@pytest.mark.parametrize(
    ("earliest", "latest", "want"),
    [
        ("2027-05", "2027-06", PASS),
        ("2027-01", "2027-01", BLOCK),
        ("2027-01", None, PASS),  # "from January" leaves May open
        ("2027-09", "2027-09", BLOCK),
        ("2027-04", "2027-04", ASK),  # a month early is worth asking about
    ],
)
def test_start(me: Profile, earliest: str, latest: str, want: Outcome) -> None:
    claim = StartClaim(quote="q", earliest=earliest, latest=latest)
    assert outcome(me, Reading(start=claim), "start date") is want


def test_gpa_is_a_question_until_the_profile_has_one(me: Profile) -> None:
    reading = Reading(gpa=GpaClaim(quote="q", minimum=3.5, scale=4))
    assert outcome(me, reading, "grades") is ASK
    assert outcome(me.model_copy(update={"gpa": 9.0}), reading, "grades") is PASS
    assert outcome(me.model_copy(update={"gpa": 6.0}), reading, "grades") is BLOCK


def test_language(me: Profile) -> None:
    need = lambda *names: Reading(language=LanguageClaim(quote="q", required=list(names)))  # noqa: E731
    assert outcome(me, need("english"), "language") is PASS
    assert outcome(me, need("English", "Mandarin"), "language") is BLOCK


def test_one_block_outweighs_everything_and_keeps_its_quote(me: Profile) -> None:
    reading = Reading(
        degree=DegreeClaim(quote="PhD students only", levels=["phd"]),
        work_auth=WorkAuthClaim(quote="We sponsor visas", policy="sponsors"),
    )
    decision = decide(posting(**ABROAD), reading, me)
    assert decision.outcome is BLOCK
    assert [r.quote for r in decision.of(BLOCK)] == ["PhD students only"]


def test_an_unproved_requirement_is_a_question_not_a_pass(me: Profile) -> None:
    assert decide(posting(), Reading(), me, doubts={"degree": ""}).outcome is ASK


@pytest.mark.parametrize(("name", "want"), [("IIT Madras", PASS), ("IIT Delhi", BLOCK)])
def test_roles_reserved_for_one_university(me: Profile, name: str, want: Outcome) -> None:
    me = me.model_copy(update={"school": ["IIT Madras", "IITM"]})
    claim = SchoolClaim(quote=f"{name} - Software Intern", names=[name])
    assert outcome(me, Reading(school=claim), "university") is want


@pytest.mark.parametrize(("country", "want"), [("US", BLOCK), ("IN", PASS)])
def test_roles_reserved_for_students_in_one_country(
    me: Profile, country: str, want: Outcome
) -> None:
    claim = SchoolClaim(quote="enrolled at a US university", names=[], countries=[country])
    assert outcome(me, Reading(school=claim), "university") is want


def test_a_note_to_applicants_from_your_country_is_shown(me: Profile) -> None:
    note = "For applicants based in India, our route is the campus placement season."
    found = decide(posting(**ABROAD, text=f"Build things.\n{note}\nApply."), Reading(), me)
    (reason,) = [r for r in found.reasons if r.rule == "your country"]
    assert (reason.outcome, reason.quote) == (ASK, note)


def test_an_office_in_your_country_is_not_a_note_to_you(me: Profile) -> None:
    text = "We have offices in Pune, India and Berlin. Candidates are reviewed weekly."
    assert outcome(me, Reading(), "your country", **ABROAD, text=text) is None


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("There is no immediate opening at this time.", ASK),
        ("We are building a pool of qualified candidates for future roles.", ASK),
        ("Sign up to our talent community. We have an opening now.", None),
    ],
)
def test_a_posting_without_an_opening_is_questioned(
    me: Profile, text: str, want: Outcome | None
) -> None:
    assert outcome(me, Reading(), "opening", text=text) is want


@pytest.mark.parametrize(
    ("name", "want"),
    [("technical field", ASK), ("a quantitative discipline", ASK), ("Nursing", BLOCK)],
)
def test_a_vague_field_is_a_question_not_a_block(me: Profile, name: str, want: Outcome) -> None:
    claim = FieldClaim(quote="q", names=[name], allows_related=False)
    assert outcome(me, Reading(field=claim), "field of study") is want


def test_a_visa_doubt_does_not_matter_where_you_can_already_work(me: Profile) -> None:
    doubts = {"work_auth": "Must be authorized to work in India."}
    assert decide(posting(), Reading(), me, doubts).outcome is PASS
    assert decide(posting(**ABROAD), Reading(), me, doubts).outcome is ASK
