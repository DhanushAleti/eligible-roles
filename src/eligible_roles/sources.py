"""Read postings from public job-board APIs.

Only APIs that companies publish for this purpose, and only where robots.txt allows it.
SmartRecruiters is left out because its robots.txt disallows everyone; LinkedIn, Indeed and
Workday are left out because they have no public API for this.
"""

from __future__ import annotations

import asyncio
import html
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from typing import Any
from urllib.parse import quote as urlquote

import httpx

from .models import Posting

USER_AGENT = "eligible-roles/0.1 (personal job search)"
Json = Any
Wanted = Callable[[str, str], bool]  # (title, employment type) -> keep?


class BoardGone(Exception):
    """The company no longer has a board at this address."""


@dataclass(frozen=True)
class Limit:
    concurrency: int
    interval: float = 0.0  # seconds between request starts


LIMITS = {
    "greenhouse": Limit(4, 0.2),  # answers 429 when read much faster than this
    "ashby": Limit(8),
    "lever": Limit(2, 1.0),  # robots.txt: Crawl-delay 1
    "workable": Limit(2, 0.5),
    "himalayas": Limit(1, 1.0),
}


class Http:
    """httpx with a per-source limit and a short retry for busy servers."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client
        self._slots = {name: asyncio.Semaphore(lim.concurrency) for name, lim in LIMITS.items()}
        self._next = dict.fromkeys(LIMITS, 0.0)

    async def json(self, source: str, url: str) -> Json:
        async with self._slots[source]:
            for attempt in range(5):
                await self._pace(source)
                response = await self._client.get(url)
                if response.status_code in (404, 410):
                    raise BoardGone(url)
                if response.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                    # Hold back every request to this source, not just this one.
                    after = response.headers.get("retry-after", "")
                    wait = float(after) if after.isdigit() else 5.0 * 2**attempt
                    resume = time.monotonic() + min(wait, 60)
                    self._next[source] = max(self._next[source], resume)
                    continue
                response.raise_for_status()
                return response.json()
        raise AssertionError("unreachable")

    async def _pace(self, source: str) -> None:
        now = time.monotonic()
        start = max(now, self._next[source])
        self._next[source] = start + LIMITS[source].interval
        if start > now:
            await asyncio.sleep(start - now)


class _Text(HTMLParser):
    BLOCKS = frozenset({"p", "div", "br", "li", "ul", "ol", "h1", "h2", "h3", "h4", "h5", "tr"})

    def __init__(self) -> None:
        super().__init__()
        self.out: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.BLOCKS:
            self.out.append("\n- " if tag == "li" else "\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCKS:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        self.out.append(data)


def to_text(markup: str) -> str:
    parser = _Text()
    parser.feed(markup)
    parser.close()
    lines = (re.sub(r"\s+", " ", line).strip() for line in "".join(parser.out).split("\n"))
    return "\n".join(line for line in lines if line and line != "-")


def _day(value: object) -> date | None:
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(seconds, UTC).date()
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _company(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").title()


async def _greenhouse(http: Http, board: str, wanted: Wanted) -> list[Posting]:
    base = f"https://boards-api.greenhouse.io/v1/boards/{urlquote(board)}/jobs"
    jobs = [j for j in (await http.json("greenhouse", base))["jobs"] if wanted(j["title"], "")]

    texts: dict[int, str] = {}
    if len(jobs) > 2:  # one large answer is kinder to the server than many small ones
        everything = (await http.json("greenhouse", f"{base}?content=true"))["jobs"]
        texts = {j["id"]: j.get("content") or "" for j in everything}

    async def one(job: Json) -> Posting | None:
        try:
            if job["id"] not in texts:
                full = await http.json("greenhouse", f"{base}/{job['id']}")
                texts[job["id"]] = full.get("content") or ""
        except BoardGone:  # closed between the two requests
            return None
        place = (job.get("location") or {}).get("name") or ""
        return Posting(
            uid=f"greenhouse:{board}:{job['id']}",
            source="greenhouse",
            board=board,
            company=(job.get("company_name") or _company(board)).strip(),
            title=job["title"].strip(),
            url=job["absolute_url"],
            locations=[place] if place else [],
            remote="remote" in place.lower(),
            posted=_day(job.get("first_published")),
            deadline=_day(job.get("application_deadline")),
            text=to_text(html.unescape(texts[job["id"]])),
        )

    return [p for p in await asyncio.gather(*map(one, jobs)) if p]


async def _lever(http: Http, board: str, wanted: Wanted) -> list[Posting]:
    url = f"https://api.lever.co/v0/postings/{urlquote(board)}?mode=json"
    out = []
    for job in await http.json("lever", url):
        cats = job.get("categories") or {}
        kind = cats.get("commitment") or ""
        if not wanted(job["text"], kind):
            continue
        sections = [job.get("descriptionPlain") or ""]
        sections += [f"{x['text']}\n{to_text(x['content'])}" for x in job.get("lists") or []]
        sections.append(job.get("additionalPlain") or "")
        out.append(
            Posting(
                uid=f"lever:{board}:{job['id']}",
                source="lever",
                board=board,
                company=_company(board),
                title=job["text"].strip(),
                url=job["hostedUrl"],
                locations=cats.get("allLocations") or [x for x in [cats.get("location")] if x],
                remote=job.get("workplaceType") == "remote",
                employment_type=kind,
                posted=_day(job.get("createdAt")),
                text="\n".join(s for s in sections if s).strip(),
            )
        )
    return out


async def _ashby(http: Http, board: str, wanted: Wanted) -> list[Posting]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{urlquote(board)}"
    out = []
    for job in (await http.json("ashby", url)).get("jobs") or []:
        kind = job.get("employmentType") or ""
        if not wanted(job["title"], kind) or job.get("isListed") is False:
            continue
        places = [job.get("location") or ""]
        places += [x.get("location") or "" for x in job.get("secondaryLocations") or []]
        country = ((job.get("address") or {}).get("postalAddress") or {}).get("addressCountry")
        if country and country not in places[0]:
            places[0] = f"{places[0]}, {country}".strip(", ")
        out.append(
            Posting(
                uid=f"ashby:{board}:{job['id']}",
                source="ashby",
                board=board,
                company=_company(board),
                title=job["title"].strip(),
                url=job["jobUrl"],
                locations=[p for p in places if p],
                # isRemote is also true for hybrid jobs, so it is only a fallback.
                remote=(job.get("workplaceType") or "Remote") == "Remote"
                and bool(job.get("isRemote")),
                employment_type=kind,
                posted=_day(job.get("publishedAt")),
                text=(job.get("descriptionPlain") or "").strip(),
            )
        )
    return out


async def _workable(http: Http, board: str, wanted: Wanted) -> list[Posting]:
    url = f"https://apply.workable.com/api/v1/widget/accounts/{urlquote(board)}?details=true"
    data = await http.json("workable", url)
    out = []
    for job in data.get("jobs") or []:
        kind = job.get("employment_type") or ""
        if not wanted(job["title"], kind):
            continue
        spots = job.get("locations") or [job]
        places = [", ".join(x for x in (s.get("city"), s.get("country")) if x) for s in spots]
        out.append(
            Posting(
                uid=f"workable:{board}:{job['shortcode']}",
                source="workable",
                board=board,
                company=(data.get("name") or _company(board)).strip(),
                title=job["title"].strip(),
                url=job["url"],
                locations=[p for p in places if p],
                remote=bool(job.get("telecommuting")),
                employment_type=kind,
                posted=_day(job.get("published_on")),
                text=to_text(job.get("description") or ""),
            )
        )
    return out


async def _himalayas(http: Http, board: str, wanted: Wanted) -> list[Posting]:
    """Remote jobs open to one country. `board` is '<employment type>/<ISO country>'."""
    kind, country = board.split("/")
    base = "https://himalayas.app/jobs/api/search"
    out: list[Posting] = []
    for page in range(1, 26):
        url = f"{base}?employment_type={urlquote(kind)}&country={country}&sort=recent&page={page}"
        jobs = (await http.json("himalayas", url)).get("jobs") or []
        for job in jobs:
            if wanted(job["title"], kind):
                out.append(
                    Posting(
                        uid=f"himalayas:{country}:{job['guid'].rstrip('/').rsplit('/', 1)[-1]}",
                        source="himalayas",
                        board=board,
                        company=job["companyName"].strip(),
                        title=job["title"].strip(),
                        url=job.get("applicationLink") or job["guid"],
                        locations=job.get("locationRestrictions") or ["Worldwide"],
                        remote=True,
                        employment_type=kind,
                        posted=_day(job.get("pubDate")),
                        deadline=_day(job.get("expiryDate")),
                        text=to_text(job.get("description") or ""),
                    )
                )
        if len(jobs) < 20:
            break
    return out


Adapter = Callable[[Http, str, Wanted], Awaitable[list[Posting]]]
ADAPTERS: dict[str, Adapter] = {
    "greenhouse": _greenhouse,
    "lever": _lever,
    "ashby": _ashby,
    "workable": _workable,
    "himalayas": _himalayas,
}
