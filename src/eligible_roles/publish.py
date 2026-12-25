"""A public list of technical internships outside the US, or remote. No profile is involved."""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import quote as urlquote
from urllib.parse import urlsplit

from .llm import Asker, in_parallel
from .models import Posting, Reading
from .pipeline import is_current, merge_duplicates
from .places import countries
from .reader import Checked, read
from .store import Store

TECH = (
    "software", "data", "machine learning", "ml", "ai", "research", "quant", "engineer",
    "developer", "backend", "frontend", "full stack", "full-stack", "platform", "infrastructure",
    "security", "robotics", "trading", "trader", "algorithm", "analytics", "scientist", "product",
)  # fmt: skip
_VISA = {"sponsors": "sponsors", "no_sponsorship": "no", "citizens_only": "citizens only"}


def _tech(p: Posting) -> bool:
    words = f" {p.title.lower().replace(',', ' ').replace('/', ' ')} "
    return any(f" {t}" in words for t in TECH)


def _places(p: Posting) -> set[str]:
    return {c for loc in p.locations for c in countries(loc)}


def _cell(text: str) -> str:
    """Posting text comes from outside, so nothing in it may act as Markdown or HTML."""
    text = " ".join(text.replace("|", "/").split())
    return re.sub(r"([\\`*_\[\]<>])", r"\\\1", text)


def _url(url: str) -> str:
    return urlquote(url, safe=":/?#@!$&+,;=%~")


def _row(p: Posting, r: Reading) -> dict[str, str]:
    grad = r.graduation
    return {
        "company": p.company,
        "title": p.title,
        "url": p.url,
        "countries": ", ".join(sorted(_places(p))) or ("remote" if p.remote else "?"),
        "remote": "yes" if p.remote else "",
        "degree": ", ".join(r.degree.levels) if r.degree else "",
        "graduating": f"{grad.earliest or ''} to {grad.latest or ''}".strip() if grad else "",
        "visa": _VISA[r.work_auth.policy] if r.work_auth else "",
        "posted": p.posted.isoformat() if p.posted else "",
        "closes": p.deadline.isoformat() if p.deadline else "",
    }


def publish(store: Store, asker: Asker, out: Path, limit: int, today: date) -> int:
    pool = [
        p
        for p in merge_duplicates(store.open_postings())
        if _tech(p) and _places(p) != {"US"} and is_current(p, today)
        and (_places(p) or p.remote) and p.source != "himalayas"
        and urlsplit(p.url).scheme in ("http", "https")
    ]  # fmt: skip
    pool.sort(key=lambda p: p.posted or date.min, reverse=True)
    rows = []
    for p, got in in_parallel(lambda p: read(p, asker), pool[:limit]):
        if isinstance(got, Checked):
            rows.append(_row(p, got.reading))
    rows.sort(key=lambda r: (r["countries"], r["company"].lower(), r["title"].lower()))
    out.with_suffix(".json").write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    lines = [
        "# Open technical internships outside the US",
        "",
        f"{len(rows)} roles that were open on {today:%d %B %Y}, read from company job boards by "
        "`eligible publish`. Blank means the posting does not say. The columns are read by a "
        "language model and checked against the posting, but check the posting yourself before "
        "you rely on one.",
        "",
        "| Where | Company | Role | Degree | Graduating | Visa | Posted | Closes |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        cells = [r["countries"], _cell(r["company"]), f"[{_cell(r['title'])}]({_url(r['url'])})"]
        cells += [r["degree"], r["graduating"], r["visa"], r["posted"], r["closes"]]
        lines.append("| " + " | ".join(cells) + " |")
    out.write_text("\n".join(lines) + "\n")
    return len(rows)
