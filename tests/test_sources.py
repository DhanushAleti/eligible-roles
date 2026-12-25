"""Adapters run against small invented payloads shaped like each API."""

import asyncio

import httpx
import pytest

from eligible_roles import sources
from eligible_roles.boards import find_links, merge
from eligible_roles.fetch import fetch, title_fits, wants
from eligible_roles.models import Posting, Profile
from eligible_roles.store import Store

PAYLOADS = {
    "boards-api.greenhouse.io/v1/boards/acme/jobs": {
        "jobs": [
            {"id": 1, "title": "Data Intern", "absolute_url": "https://x/1", "company_name": "Acme ",
             "location": {"name": "Remote, India"}, "first_published": "2026-12-01T10:00:00-05:00",
             "application_deadline": None},
            {"id": 2, "title": "VP Finance", "absolute_url": "https://x/2", "location": None},
        ]
    },
    "boards-api.greenhouse.io/v1/boards/acme/jobs/1": {
        "content": "&lt;p&gt;Use &lt;b&gt;SQL&lt;/b&gt;&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;/ul&gt;"
    },
    "api.lever.co/v0/postings/acme": [
        {"id": "a", "text": "ML Intern", "hostedUrl": "https://x/a", "createdAt": 1796083200000,
         "categories": {"commitment": "Intern", "allLocations": ["Pune", "Berlin"]},
         "workplaceType": "hybrid", "descriptionPlain": "Hello",
         "lists": [{"text": "Needs", "content": "<li>Python</li>"}], "additionalPlain": "Bye"}
    ],
    "api.ashbyhq.com/posting-api/job-board/acme": {
        "jobs": [
            {"id": "b", "title": "Residency", "employmentType": "Intern", "jobUrl": "https://x/b",
             "location": "Main office", "isRemote": True, "workplaceType": "Hybrid", "publishedAt": "2026-11-02T00:00:00Z",
             "address": {"postalAddress": {"addressCountry": "Singapore"}},
             "descriptionPlain": "Build."},
            {"id": "c", "title": "Hidden Intern", "isListed": False, "jobUrl": "https://x/c"},
        ]
    },
    "apply.workable.com/api/v1/widget/accounts/acme": {
        "name": "Acme GmbH",
        "jobs": [{"shortcode": "D", "title": "Research Intern", "url": "https://x/d",
                  "city": "Wien", "country": "Austria", "telecommuting": True,
                  "published_on": "2026-10-10", "description": "<p>Hi</p>"}],
    },
}  # fmt: skip


def run(source: str, handler=None) -> list[Posting]:
    def default(request: httpx.Request) -> httpx.Response:
        body = PAYLOADS.get(f"{request.url.host}{request.url.path}")
        return httpx.Response(200, json=body) if body is not None else httpx.Response(404)

    async def go() -> list[Posting]:
        transport = httpx.MockTransport(handler or default)
        async with httpx.AsyncClient(transport=transport) as client:
            return await sources.ADAPTERS[source](sources.Http(client), "acme", wants("internship"))

    return asyncio.run(go())


def test_greenhouse_unescapes_html_and_skips_other_roles() -> None:
    (p,) = run("greenhouse")
    assert (p.company, p.title, p.remote) == ("Acme", "Data Intern", True)
    assert p.text == "Use SQL\n- Python"
    assert str(p.posted) == "2026-12-01"


def test_lever_joins_every_section() -> None:
    (p,) = run("lever")
    assert p.locations == ["Pune", "Berlin"]
    assert p.text == "Hello\nNeeds\n- Python\nBye"


def test_ashby_uses_employment_type_and_hides_unlisted() -> None:
    (p,) = run("ashby")
    assert p.title == "Residency"
    assert p.locations == ["Main office, Singapore"]
    assert not p.remote  # Ashby sets isRemote on hybrid jobs too


def test_workable() -> None:
    (p,) = run("workable")
    assert (p.company, p.locations, p.remote) == ("Acme GmbH", ["Wien, Austria"], True)


def test_a_missing_board_is_gone_not_empty() -> None:
    with pytest.raises(sources.BoardGone):
        run("ashby", lambda _: httpx.Response(404))


def test_busy_server_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    async def no_wait(_: float) -> None: ...

    monkeypatch.setattr(sources.asyncio, "sleep", no_wait)

    def handler(_: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429) if len(calls) < 3 else httpx.Response(200, json={"jobs": []})

    assert run("ashby", handler) == []
    assert len(calls) == 3


def test_boards_read_recently_are_not_read_again(monkeypatch: pytest.MonkeyPatch) -> None:
    store, calls = Store(":memory:"), []

    async def one(_: object, board: str, __: object) -> list[Posting]:
        calls.append(board)
        if board == "flaky" and calls.count("flaky") == 1:
            raise httpx.ConnectError("down")
        return []

    monkeypatch.setitem(sources.ADAPTERS, "ashby", one)
    for _ in range(2):
        fetch(store, {"ashby": ["good", "flaky"]}, "internship", lambda _: None, fresh_hours=12)
    assert sorted(calls) == ["flaky", "flaky", "good"]


def test_failed_check_never_closes_postings(monkeypatch: pytest.MonkeyPatch) -> None:
    store = Store(":memory:")
    p = Posting(uid="ashby:acme:1", source="ashby", board="acme", company="A", title="T", url="u")
    store.save_board("ashby", "acme", [p])

    async def broken(*_: object) -> list[Posting]:
        raise httpx.ConnectError("down")

    monkeypatch.setitem(sources.ADAPTERS, "ashby", broken)
    tally = fetch(store, {"ashby": ["acme"]}, "internship", lambda _: None)
    assert tally["errors"] == 1
    assert store.open_postings() == [p]
    store.save_board("ashby", "acme", [])  # a check that worked and did not see it
    assert store.open_postings() == []


def test_board_links() -> None:
    text = (
        "https://boards.greenhouse.io/acme/jobs/1 https://job-boards.greenhouse.io/Acme/jobs/2 "
        "https://boards.greenhouse.io/embed/job_app?token=3 https://jobs.lever.co/beta-co/x "
        "https://jobs.ashbyhq.com/Gamma/y https://apply.workable.com/delta/j/Z/"
    )
    assert find_links(text) == {
        "greenhouse": ["acme"], "lever": ["beta-co"], "ashby": ["Gamma"], "workable": ["delta"],
    }  # fmt: skip
    assert merge({"ashby": ["Gamma"]}, {"ashby": ["gamma", "alpha"]}) == {
        "ashby": ["alpha", "Gamma"]
    }


@pytest.mark.parametrize(
    ("title", "kind", "want"),
    [
        ("Software Engineering Internship", "", True),
        ("Internal Auditor", "", False),
        ("International Sales Lead", "", False),
        ("Research Residency", "Intern", True),
        ("Software Engineer", "FullTime", False),
        ("Co-op, Data", "", True),
    ],
)
def test_internship_titles(title: str, kind: str, want: bool) -> None:
    assert wants("internship")(title, kind) is want


def test_title_filter_matches_word_starts(me: Profile) -> None:
    picky = me.model_copy(update={"title_include": ["ai", "data"], "title_exclude": ["sales"]})
    assert title_fits("AI Intern", picky)
    assert title_fits("Database Intern", picky)
    assert not title_fits("Retail Intern", picky)  # "ai" inside a word is not AI
    assert not title_fits("Data Sales Intern", picky)
