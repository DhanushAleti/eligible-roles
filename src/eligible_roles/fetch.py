"""Check every board, keep the postings that match what the person is looking for."""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx

from .boards import Boards
from .models import Profile, Seeking
from .sources import ADAPTERS, USER_AGENT, BoardGone, Http
from .store import Store

_KIND: dict[Seeking, re.Pattern[str]] = {
    "internship": re.compile(
        r"\b(intern|interns|internship|internships|co-?op|summer analyst|summer associate|"
        r"student researcher|working student|werkstudent\w*|industrial placement|"
        r"placement student|apprentice|trainee)\b",
        re.I,
    ),
    "new_grad": re.compile(
        r"\b(new grad\w*|graduate|university grad\w*|early career|entry[- ]level|junior|campus|"
        r"associate|trainee)\b",
        re.I,
    ),
    "experienced": re.compile(r"."),
}
_INTERN_TYPE = re.compile(r"\bintern", re.I)


def wants(seeking: Seeking) -> Callable[[str, str], bool]:
    pattern = _KIND[seeking]
    if seeking == "internship":
        return lambda title, kind: bool(pattern.search(title) or _INTERN_TYPE.search(kind))
    return lambda title, kind: bool(pattern.search(title)) and not _INTERN_TYPE.search(title + kind)


def title_fits(title: str, me: Profile) -> bool:
    def hit(words: list[str]) -> bool:
        return any(re.search(rf"\b{re.escape(w)}", title, re.I) for w in words)

    return (not me.title_include or hit(me.title_include)) and not hit(me.title_exclude)


async def _check_all(
    store: Store, boards: Boards, seeking: Seeking, progress: Callable[[str], None]
) -> Counter[str]:
    tally: Counter[str] = Counter()
    total = sum(map(len, boards.values()))
    wanted = wants(seeking)
    limits = httpx.Limits(max_connections=40)
    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT}, timeout=45, limits=limits, follow_redirects=True
    ) as client:
        http = Http(client)

        async def one(source: str, board: str) -> None:
            try:
                found = await ADAPTERS[source](http, board, wanted)
            except BoardGone:
                store.fail_board(source, board, "gone")
                tally["gone"] += 1
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
                store.fail_board(source, board, f"error: {type(error).__name__}")
                tally["errors"] += 1
            else:
                store.save_board(source, board, found)
                tally["ok"] += 1
                tally["postings"] += len(found)
            tally["done"] += 1
            if tally["done"] % 200 == 0:
                progress(f"  {tally['done']}/{total} boards, {tally['postings']} postings kept")

        async def source_worker(source: str, slugs: list[str]) -> None:
            # A bounded queue per source keeps large responses from piling up in memory.
            queue = iter(slugs)

            async def worker() -> None:
                for slug in queue:
                    await one(source, slug)

            await asyncio.gather(*(worker() for _ in range(10)))

        await asyncio.gather(*(source_worker(s, b) for s, b in boards.items() if s in ADAPTERS))
    return tally


def fetch(
    store: Store,
    boards: Boards,
    seeking: Seeking,
    progress: Callable[[str], None] = print,
    fresh_hours: float = 0,
) -> Counter[str]:
    """Check boards, skipping ones that are gone or were read in the last `fresh_hours`."""
    cutoff = (datetime.now(UTC) - timedelta(hours=fresh_hours)).isoformat(timespec="seconds")
    skip = store.checked_since(cutoff) if fresh_hours else set()
    skip |= {key for key, status in store.board_status().items() if status == "gone"}
    todo = {s: [b for b in slugs if (s, b) not in skip] for s, slugs in boards.items()}
    return asyncio.run(_check_all(store, todo, seeking, progress))
