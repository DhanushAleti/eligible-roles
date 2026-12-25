"""Check a model's claims against the posting. A claim that cannot be proved is not used."""

from __future__ import annotations

import re
import unicodedata

from .models import Reading
from .places import countries

_NUMBER_WORDS = {
    w: i
    for i, w in enumerate(
        [
            "zero",
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
        ]
    )
}
_DEGREE = re.compile(
    r"bachelor|undergrad|b\.? ?tech|b\.? ?e\b|b\.? ?s\b|b\.? ?sc|b\.? ?a\b|master|m\.? ?tech|"
    r"m\.? ?s\b|m\.? ?sc|mba|ph\.? ?d|doctora|graduate|degree|student|penultimate|junior|senior",
    re.I,
)
_AUTH = re.compile(
    r"sponsor|visa|authori[sz]|citizen|right to work|clearance|work permit|permanent resident|"
    r"immigration|u\.?s\.? person|itar|eligible to work",
    re.I,
)
_CITIZEN = re.compile(r"citizen|clearance|national|u\.?s\.? person|itar", re.I)
_ANYWHERE = re.compile(
    r"anywhere|worldwide|world-wide|global|any (?:country|location)|fully distributed", re.I
)


def normal(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"[‘’ʼ`´]", "'", text)
    text = re.sub(r"[“”]", '"', text)
    text = re.sub(r"[‐-―−]", "-", text)
    return re.sub(r"[\s•·*]+", " ", text).strip().casefold()


def sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])(?<!U\.S\.)\s+|\n+", text)
    return [p.strip() for p in parts if p.strip()]


def quoted(quote: str, document: str) -> bool:
    needle = normal(quote).strip(" .…\"'-")
    return len(needle) >= 6 and needle in normal(document)


def _numbers(text: str) -> set[float]:
    found = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)}
    return found | {
        float(v) for w, v in _NUMBER_WORDS.items() if re.search(rf"\b{w}\b", text, re.I)
    }


def _years_shown(quote: str, *months: str | None) -> bool:
    if "winter" in quote.lower():  # winter 2027 starts in December 2026
        months = tuple(f"{int(m[:4]) + 1}" if m and m.endswith("-12") else m for m in months)
    short = {y[2:] for y in re.findall(r"20\d\d", " ".join(m for m in months if m))}
    return all(re.search(rf"(?:20|['’]){y}\b", quote) for y in short)


def _weeks_shown(quote: str, weeks: int) -> bool:
    numbers = _numbers(quote)
    return any(abs(n - weeks) <= 1 or abs(n * 4.345 - weeks) <= 2 for n in numbers) or (
        weeks >= 50 and "year" in quote.lower()
    )


def check(reading: Reading, document: str) -> tuple[Reading, dict[str, str]]:
    """Return the claims that hold up, and the ones that did not with their sentence if it is real."""
    kept = reading.model_copy(deep=True)
    doubts: dict[str, str] = {}

    def keep_if(name: str, holds: bool) -> None:
        if not holds:
            quote = getattr(kept, name).quote
            doubts[name] = quote if quoted(quote, document) else ""
            setattr(kept, name, None)

    for name in Reading.model_fields:
        claim = getattr(kept, name)
        if claim is not None and not quoted(claim.quote, document):
            keep_if(name, False)

    if d := kept.degree:
        keep_if("degree", bool(_DEGREE.search(d.quote)))
    if g := kept.graduation:
        keep_if("graduation", _years_shown(g.quote, g.earliest, g.latest))
    if e := kept.experience:
        shown = _numbers(e.quote)
        if "month" in e.quote.lower():
            shown |= {n / 12 for n in shown}
        keep_if("experience", any(abs(e.min_years - n) < 0.05 for n in shown))
    if w := kept.work_auth:
        pattern = _CITIZEN if w.policy == "citizens_only" else _AUTH
        keep_if("work_auth", bool(pattern.search(w.quote)))
    if f := kept.field:
        said = normal(f.quote)
        f.names = [n for n in f.names if normal(n) in said]
        keep_if("field", bool(f.names))
    if t := kept.duration:
        keep_if("duration", _weeks_shown(t.quote, t.min_weeks))
    if s := kept.start:
        keep_if(
            "start", bool(s.earliest or s.latest) and _years_shown(s.quote, s.earliest, s.latest)
        )
    if gpa := kept.gpa:
        keep_if("gpa", gpa.minimum in _numbers(gpa.quote))
    if lang := kept.language:
        said = normal(lang.quote)
        lang.required = [x for x in lang.required if normal(x) in said]
        keep_if("language", bool(lang.required))
    if u := kept.school:
        said = normal(u.quote)
        u.names = [n for n in u.names if normal(n) in said]
        u.countries = [c for c in u.countries if c in countries(u.quote)]
        keep_if("school", bool(u.names or u.countries))
    if r := kept.remote:
        # "Remote from anywhere" is the most expensive thing to get wrong, so it has to be literal.
        holds = set(r.countries) <= countries(r.quote) if r.countries else _ANYWHERE.search(r.quote)
        keep_if("remote", bool(holds))
    return kept, doubts
