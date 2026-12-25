"""Find company job boards by reading the links in public internship and new-grad lists."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx

from .sources import USER_AGENT

_RAW = "https://raw.githubusercontent.com"
LISTS = [
    f"{_RAW}/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json",
    f"{_RAW}/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json",
    f"{_RAW}/vanshb03/Summer2027-Internships/dev/.github/scripts/listings.json",
]
_LINKS = {
    "greenhouse": r"(?:boards|job-boards)\.greenhouse\.io/(?!embed\b)([A-Za-z0-9_-]+)",
    "lever": r"jobs\.lever\.co/([A-Za-z0-9_.-]+)",
    "ashby": r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)",
    "workable": r"apply\.workable\.com/(?!api\b|j/)([A-Za-z0-9_-]+)",
}
Boards = dict[str, list[str]]


def find_links(text: str) -> Boards:
    found: Boards = {}
    for source, pattern in _LINKS.items():
        unique: dict[str, str] = {}
        for slug in re.findall(pattern, text):
            unique.setdefault(slug.lower(), slug)
        found[source] = list(unique.values())
    return found


def merge(*many: Boards) -> Boards:
    out: dict[str, dict[str, str]] = {}
    for boards in many:
        for source, slugs in boards.items():
            for slug in slugs:
                out.setdefault(source, {}).setdefault(slug.lower(), slug)
    return {s: sorted(v.values(), key=str.lower) for s, v in sorted(out.items())}


def harvest() -> Boards:
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60) as client:
        return merge(*(find_links(client.get(url).raise_for_status().text) for url in LISTS))


def load(path: Path) -> Boards:
    data: Boards = json.loads(path.read_text()) if path.exists() else {}
    return data


def save(path: Path, boards: Boards) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(boards, indent=1, ensure_ascii=False) + "\n")
