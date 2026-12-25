"""Postings in, ranked shortlist out."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta

from .evidence import normal
from .fetch import title_fits
from .gate import decide
from .llm import CONFIRM_MODEL, Asker, OverBudget, in_parallel
from .match import Match, match
from .models import Decision, Outcome, Posting, Profile
from .places import countries
from .reader import Checked, read, read_with_patterns

# Boards keep some postings up for years. Older than this is more likely forgotten than open.
MAX_AGE = timedelta(days=270)


@dataclass
class Row:
    posting: Posting
    decision: Decision
    match: Match | None = None
    read_twice: bool = False


@dataclass
class Result:
    rows: list[Row] = field(default_factory=list)  # can apply or worth asking, best first
    blocked: list[Row] = field(default_factory=list)
    unread: list[tuple[Posting, str]] = field(default_factory=list)

    def why_blocked(self) -> list[tuple[str, int]]:
        return Counter(
            r.rule for row in self.blocked for r in row.decision.of(Outcome.BLOCK)
        ).most_common()


def merge_duplicates(postings: Iterable[Posting]) -> list[Posting]:
    """One role listed once per city becomes one posting with every city."""
    seen: dict[tuple[str, str, str], Posting] = {}
    for p in postings:
        key = (normal(p.company), normal(p.title), normal(p.text))
        if key in seen:
            first = seen[key]
            extra = [x for x in p.locations if x not in first.locations]
            seen[key] = first.model_copy(
                update={"locations": first.locations + extra, "remote": first.remote or p.remote}
            )
        else:
            seen[key] = p
    return list(seen.values())


def is_current(p: Posting, today: date) -> bool:
    expired = p.deadline is not None and p.deadline < today
    return not expired and not (p.posted and today - p.posted > MAX_AGE)


def candidates(postings: Iterable[Posting], me: Profile, today: date) -> list[Posting]:
    """Worth reading, most reachable first: at home or remote, then abroad."""
    skip = {normal(c) for c in me.skip_companies}
    kept = [
        p
        for p in merge_duplicates(postings)
        if title_fits(p.title, me) and normal(p.company) not in skip and is_current(p, today)
    ]

    def reach(p: Posting) -> tuple[int, int]:
        places = {c for loc in p.locations for c in countries(loc)}
        home = bool(places & set(me.authorized_in))
        tier = 0 if home else 1 if p.remote or not places else 3 if places == {"US"} else 2
        return tier, -(p.posted or date.min).toordinal()

    return sorted(kept, key=reach)


def shortlist(
    postings: list[Posting],
    me: Profile,
    asker: Asker | None,
    match_top: int = 40,
    progress: Callable[[str], None] = print,
) -> Result:
    result = Result()

    def judge(posting: Posting, checked: Checked) -> None:
        decision = decide(posting, checked.reading, me, checked.doubts)
        row = Row(posting, decision)
        (result.blocked if decision.outcome is Outcome.BLOCK else result.rows).append(row)

    if asker is None:
        for p in postings:
            judge(p, read_with_patterns(p))
        result.rows.sort(key=_order)
        return result

    for n, (p, got) in enumerate(in_parallel(lambda p: read(p, asker), postings), 1):
        if isinstance(got, Exception):
            result.unread.append((p, str(got)))
        else:
            judge(p, got)
        if n % 50 == 0:
            progress(f"  read {n}/{len(postings)}, ${asker.spent:.2f} at list price")

    # Spend the stronger model on the most reachable roles first.
    reachable = {p.uid: n for n, p in enumerate(postings)}
    result.rows.sort(key=lambda r: (r.decision.outcome is Outcome.ASK, reachable[r.posting.uid]))
    for row, again in in_parallel(
        lambda r: read(r.posting, asker, CONFIRM_MODEL), result.rows[:match_top]
    ):
        if isinstance(again, Checked):
            row.decision = decide(row.posting, again.reading, me, again.doubts)
            row.read_twice = True
        elif isinstance(again, OverBudget):
            progress(f"  {again}")
    result.blocked += [r for r in result.rows if r.decision.outcome is Outcome.BLOCK]
    result.rows = [r for r in result.rows if r.decision.outcome is not Outcome.BLOCK]
    if me.facts:
        top = [r for r in result.rows if r.read_twice]
        for row, matched in in_parallel(lambda r: match(r.posting, me, asker), top):
            if isinstance(matched, Match):
                row.match = matched
            elif isinstance(matched, OverBudget):
                progress(f"  {matched}")
    result.rows.sort(key=_order)
    return result


def _order(row: Row) -> tuple[bool, bool, float, int]:
    score = row.match.score if row.match else 0.0
    posted = (row.posting.posted or date.min).toordinal()
    return row.match is None, row.decision.outcome is Outcome.ASK, -score, -posted
