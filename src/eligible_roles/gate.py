"""Decide whether a person can apply. No model is involved here.

BLOCK needs a stated requirement the person fails. ASK means the posting leaves it open or it is
close enough to be worth an email. Silence never becomes PASS when a visa is at stake.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from types import MappingProxyType

from .evidence import sentences
from .models import Decision, Outcome, Posting, Profile, Reading, Reason
from .places import countries

PASS, ASK, BLOCK = Outcome.PASS, Outcome.ASK, Outcome.BLOCK

# How far past a stated limit is still worth asking about.
NEAR_EXPERIENCE_YEARS = 1
NEAR_WEEKS = 3
NEAR_MONTHS = 1
NEAR_GRADUATION_MONTHS = 3  # only when the posting names a season or "early 2028", not a month

_VAGUE_DATE = re.compile(r"\b(early|mid|late|spring|summer|fall|autumn|winter)\b", re.I)
_VAGUE_FIELD = re.compile(r"\b(technical|quantitative|analytical|scientific)\b")
_ANY_FIELD = re.compile(r"\b(any|all)\b.*\b(field|major|discipline|degree|background|subject)s?\b")


def _month(value: str) -> int:
    year, month = value.split("-")[:2]
    return int(year) * 12 + int(month)


def _words(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _field_matches(name: str, me: Profile) -> bool:
    name = _words(name)
    if _ANY_FIELD.search(name) or _words(me.field) in name:
        return True
    # An alias has to be the whole name, give or take filler: "engineering" matches
    # "an engineering field" but not "electrical engineering".
    core = re.sub(
        r"\b(an?|the|any|other|related|field|fields|degree|discipline|major|in|of)\b", " ", name
    )
    return " ".join(core.split()) in {_words(a) for a in me.field_aliases}


def _work_authorization(posting: Posting, reading: Reading, me: Profile) -> Reason:
    rule = "work authorization"
    remote, auth = reading.remote, reading.work_auth
    quote = auth.quote if auth else ""
    if remote and (not remote.countries or set(remote.countries) & set(me.authorized_in)):
        return Reason(
            rule=rule, outcome=PASS, detail="Remote from your country", quote=remote.quote
        )

    places = {c for loc in posting.locations for c in countries(loc)}
    if remote:
        places |= set(remote.countries)
        quote = quote or remote.quote
    if places & set(me.authorized_in):
        return Reason(rule=rule, outcome=PASS, detail="You can already work there")
    if not places:
        return Reason(rule=rule, outcome=ASK, detail="The posting does not make the country clear")

    where = ", ".join(sorted(places))
    if auth is None:
        return Reason(
            rule=rule,
            outcome=ASK,
            quote=quote,
            detail=f"You need a visa for {where} and the posting does not mention sponsorship",
        )
    if auth.policy == "sponsors":
        return Reason(rule=rule, outcome=PASS, detail=f"Sponsors visas ({where})", quote=quote)
    if auth.policy == "citizens_only" and places & set(me.citizen_of):
        return Reason(rule=rule, outcome=PASS, detail="Citizens only, and you are one", quote=quote)
    why = "Citizens only" if auth.policy == "citizens_only" else "No visa sponsorship"
    return Reason(rule=rule, outcome=BLOCK, detail=f"{why} ({where})", quote=quote)


_APPLICANTS = re.compile(r"\b(applicants?|candidates?|students?|residents?|nationals?)\b", re.I)
_NO_OPENING = re.compile(
    r"no (?:immediate|current|specific) (?:job )?(?:opening|vacanc|position)|"
    r"(?:pool|pipeline) of (?:qualified |talented |potential |future )?candidates",
    re.I,
)


def _notes(posting: Posting, me: Profile) -> list[tuple[str, str, str]]:
    """Sentences a form of fixed fields would miss. They are shown, never interpreted."""
    abroad = not {c for loc in posting.locations for c in countries(loc)} & set(me.authorized_in)
    found: dict[str, tuple[str, str, str]] = {}
    for line in sentences(posting.text):
        if _NO_OPENING.search(line):
            found.setdefault("opening", ("opening", "May not be an open job yet", line))
        if abroad and _APPLICANTS.search(line) and me.country in countries(line):
            detail = "Has a note about applicants from your country"
            found.setdefault("your country", ("your country", detail, line))
    return list(found.values())


def _weeks(start: date, end: date) -> int:
    return (end - start).days // 7


def decide(
    posting: Posting,
    reading: Reading,
    me: Profile,
    doubts: Mapping[str, str] = MappingProxyType({}),
) -> Decision:
    """`doubts` maps a requirement nobody could settle to its sentence. Each becomes a question."""
    reasons = [_work_authorization(posting, reading, me)]

    def add(rule: str, outcome: Outcome, detail: str, quote: str) -> None:
        reasons.append(Reason(rule=rule, outcome=outcome, detail=detail, quote=quote))

    if (d := reading.degree) and d.levels:
        ok = me.level in d.levels
        add("degree", PASS if ok else BLOCK, f"Open to: {', '.join(d.levels)}", d.quote)

    if g := reading.graduation:
        mine = _month(me.graduates)
        if g.earliest is None and g.latest is None:
            add("graduation", ASK, "Mentions a graduation date without a clear range", g.quote)
        else:
            early = _month(g.earliest) - mine if g.earliest else 0
            late = mine - _month(g.latest) if g.latest else 0
            missed = max(early, late)
            near = missed <= NEAR_GRADUATION_MONTHS and _VAGUE_DATE.search(g.quote)
            result = PASS if missed <= 0 else ASK if near else BLOCK
            span = f"{g.earliest or 'any time'} to {g.latest or 'any time'}"
            add("graduation", result, f"Wants graduation {span}", g.quote)

    if e := reading.experience:
        gap = e.min_years - me.experience_years
        result = PASS if gap <= 0 else ASK if gap <= NEAR_EXPERIENCE_YEARS else BLOCK
        add("experience", result, f"Asks for {e.min_years:g}+ years", e.quote)

    if (f := reading.field) and f.names:
        ok = any(_field_matches(n, me) for n in f.names)
        loose = f.allows_related or any(_VAGUE_FIELD.search(_words(n)) for n in f.names)
        result = PASS if ok else ASK if loose else BLOCK
        tail = " or related" if f.allows_related else ""
        add("field of study", result, f"Wants {', '.join(f.names)}{tail}", f.quote)

    if (t := reading.duration) and me.available_until:
        short = t.min_weeks - _weeks(me.available_from, me.available_until)
        result = PASS if short <= 0 else ASK if short <= NEAR_WEEKS else BLOCK
        add("duration", result, f"At least {t.min_weeks} weeks", t.quote)

    if s := reading.start:
        free = me.available_from.year * 12 + me.available_from.month
        until = me.available_until
        too_early = s.latest is not None and _month(s.latest) < free
        too_late = bool(
            until and s.earliest and _month(s.earliest) >= until.year * 12 + until.month
        )
        if too_early and s.latest and free - _month(s.latest) <= NEAR_MONTHS:
            result = ASK
        else:
            result = BLOCK if too_early or too_late else PASS
        add("start date", result, f"Starts {s.earliest or '?'} to {s.latest or 'open'}", s.quote)

    if gpa := reading.gpa:
        want = f"{gpa.minimum:g}/{gpa.scale:g}"
        if me.gpa is None:
            add("grades", ASK, f"Asks for {want}; your profile has no grade", gpa.quote)
        else:
            ok = me.gpa / me.gpa_scale >= gpa.minimum / gpa.scale
            add("grades", PASS if ok else BLOCK, f"Asks for {want}", gpa.quote)

    if (lang := reading.language) and lang.required:
        spoken = {x.lower() for x in me.languages}
        missing = [x for x in lang.required if x.lower() not in spoken]
        detail = f"Needs {', '.join(missing or lang.required)}"
        add("language", BLOCK if missing else PASS, detail, lang.quote)

    if (u := reading.school) and (u.names or u.countries):
        schools = {_words(x) for x in me.school}
        ok = any(_words(n) in schools for n in u.names) or me.country in u.countries
        who = ", ".join(u.names or u.countries)
        add("university", PASS if ok else BLOCK, f"Only for students in {who}", u.quote)

    for rule, detail, line in _notes(posting, me):
        add(rule, ASK, detail, line)

    settled = reasons[0].outcome is PASS  # a visa doubt is moot where you can already work
    for name, sentence in doubts.items():
        if name == "work_auth" and settled:
            continue
        label = name.replace("_", " ")
        add(label, ASK, f"May have a {label} requirement; check the posting", sentence)

    outcomes = {r.outcome for r in reasons}
    overall = BLOCK if BLOCK in outcomes else ASK if ASK in outcomes else PASS
    return Decision(outcome=overall, reasons=reasons)
