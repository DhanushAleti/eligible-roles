"""The whole path with a scripted model, including a model that lies."""

from datetime import date
from pathlib import Path

import pytest
from conftest import posting

from eligible_roles.llm import CONFIRM_MODEL, Answer, Asker, LLMError
from eligible_roles.match import Match, Requirement, checked
from eligible_roles.models import Fact, Outcome, Profile
from eligible_roles.packet import draft, prepare, render
from eligible_roles.pipeline import candidates, shortlist
from eligible_roles.publish import publish
from eligible_roles.report import page
from eligible_roles.store import Store

TODAY = date(2026, 12, 25)


class Script:
    """Answers by posting title; anything not scripted fails like a real outage."""

    def __init__(self, **by_title: dict) -> None:
        self.by_title, self.calls = by_title, 0

    def ask(self, model: str, system: str, user: str, schema: dict) -> Answer:
        self.calls += 1
        for title, data in self.by_title.items():
            if f"Title: {title} " in user or f"Title: {title}\n" in user:
                kind = "match" if "<facts>" in user else "read"
                kind = "note" if "note" in schema["properties"] else kind
                if kind == "read" and model == CONFIRM_MODEL and "reread" in data:
                    kind = "reread"
                if kind in data:
                    return Answer(data[kind], 0.01)
        raise LLMError("no answer")


def asker(script: Script, usd: float = 1.0) -> Asker:
    return Asker(Store(":memory:"), script, usd)


FACTS = [Fact(id="sql", text="Wrote SQL reports for 40 sensors.")]


def test_good_blocked_and_unread_postings_go_to_different_places(me: Profile) -> None:
    me = me.model_copy(update={"facts": FACTS})
    script = Script(
        Good={
            "read": {},
            "match": {"work": "Reports.", "requirements": [
                {"quote": "You know SQL", "must_have": True, "status": "met", "fact_ids": ["sql"]}]},
        },
        Phd={"read": {"degree": {"quote": "PhD students only", "levels": ["phd"]}}},
    )  # fmt: skip
    rows = [
        posting(uid="1", title="Good", text="You know SQL."),
        posting(uid="2", title="Phd", text="PhD students only."),
        posting(uid="3", title="Broken", text="x"),
    ]
    result = shortlist(rows, me, asker(script), progress=lambda _: None)
    assert [r.posting.uid for r in result.rows] == ["1"]
    assert result.rows[0].match and result.rows[0].match.summary == "1 of 1 must-haves met"
    assert result.why_blocked() == [("degree", 1)]
    assert [p.uid for p, _ in result.unread] == ["3"]


def test_survivors_get_a_second_reading_and_it_wins(me: Profile) -> None:
    grade = {"quote": "Final-year PhD students", "levels": ["phd"]}
    script = Script(A={"read": {}, "reread": {"degree": grade}}, B={"read": {}})
    rows = [posting(uid=t, title=t, text="Final-year PhD students.") for t in "AB"]
    result = shortlist(rows, me, asker(script), progress=lambda _: None)
    assert [r.posting.uid for r in result.rows] == ["B"]
    assert [r.posting.uid for r in result.blocked] == ["A"]


def test_a_role_read_once_is_ranked_below_and_says_so(me: Profile) -> None:
    me = me.model_copy(update={"facts": FACTS})
    found = {"work": "w", "requirements": []}
    script = Script(A={"read": {}, "reread": {"degree": {"quote": "PhD only", "levels": ["phd"]}}},
                    B={"read": {}, "match": found}, C={"read": {}, "match": found})  # fmt: skip
    rows = [posting(uid=t, title=t, text="PhD only.") for t in "ABC"]
    result = shortlist(rows, me, asker(script), match_top=2, progress=lambda _: None)
    assert [(r.posting.uid, r.read_twice, bool(r.match)) for r in result.rows] == [
        ("B", True, True),
        ("C", False, False),
    ]
    assert page(result, {}, TODAY).count("Read once") == 1


def test_an_invented_block_becomes_a_question(me: Profile) -> None:
    script = Script(A={"read": {"degree": {"quote": "PhD required", "levels": ["phd"]}}})
    row = posting(title="A", text="Students welcome.")
    result = shortlist([row], me, asker(script), progress=lambda _: None)
    assert result.blocked == []
    assert result.rows[0].decision.outcome is Outcome.ASK


def test_match_evidence_is_checked() -> None:
    raw = Match(work="w", requirements=[
        Requirement(quote="You know SQL", must_have=True, status="met", fact_ids=["sql"]),
        Requirement(quote="You know SQL", must_have=True, status="met", fact_ids=["sql"]),
        Requirement(quote="You know Rust", must_have=True, status="met", fact_ids=["made-up"]),
        Requirement(quote="Ten years of COBOL", must_have=True, status="met", fact_ids=["sql"]),
    ])  # fmt: skip
    good = checked(raw, "You know SQL. You know Rust.", {"sql"})
    assert [(r.quote, r.status) for r in good.requirements] == [
        ("You know SQL", "met"), ("You know Rust", "missing"),
    ]  # fmt: skip
    assert good.score == 0.5


def test_answers_are_cached_and_the_budget_holds(me: Profile) -> None:
    script = Script(A={"read": {}}, B={"read": {}})
    a = asker(script, usd=0.01)
    a.ask("m", "s", "Title: A\n", {"properties": {}})
    a.ask("m", "s", "Title: A\n", {"properties": {}})
    assert script.calls == 1
    result = shortlist([posting(title="B")], me, a, progress=lambda _: None)
    assert "stopped at $0.01" in result.unread[0][1]
    assert script.calls == 1


def test_candidates_put_reachable_roles_first(me: Profile) -> None:
    rows = [
        posting(uid="us", title="1", locations=["Austin, TX"]),
        posting(uid="uk", title="2", locations=["London"]),
        posting(uid="remote", title="3", locations=["Remote"], remote=True),
        posting(uid="home", title="4"),
        posting(uid="closed", title="5", deadline=date(2026, 12, 24)),
        posting(uid="ghost", title="6", posted=date(2022, 1, 6)),
    ]
    assert [p.uid for p in candidates(rows, me, TODAY)] == ["home", "remote", "uk", "us"]


def test_same_role_in_two_cities_is_one_row(me: Profile) -> None:
    rows = [posting(uid="1", locations=["Pune"]), posting(uid="2", locations=["Delhi"])]
    (one,) = candidates(rows, me, TODAY)
    assert one.locations == ["Pune", "Delhi"]


@pytest.mark.parametrize(
    ("note", "ids", "problem"),
    [
        ("I wrote SQL reports for 40 sensors.", ["sql"], None),
        ("I wrote SQL reports for 400 sensors.", ["sql"], "numbers from nowhere"),
        ("I wrote SQL reports.", ["sql", "nobel"], "facts that do not exist"),
    ],
)
def test_draft_notes_cannot_invent(me: Profile, note: str, ids: list, problem: str | None) -> None:
    me = me.model_copy(update={"facts": FACTS})
    script = Script(A={"note": {"note": note, "fact_ids": ids}})
    if problem:
        with pytest.raises(LLMError, match=problem):
            draft(posting(title="A"), me, asker(script))
    else:
        assert draft(posting(title="A"), me, asker(script)).note == note


def test_page_escapes_hostile_postings(me: Profile) -> None:
    bad = posting(title="<script>alert(1)</script>", url="javascript:alert(1)", company='"><img>')
    script = Script(**{"<script>alert(1)</script>": {"read": {}}})
    html = page(shortlist([bad], me, asker(script), progress=lambda _: None), {}, TODAY)
    assert "<script>alert" not in html
    assert "javascript:" not in html
    assert "<img>" not in html


def test_public_list_and_page_defuse_hostile_text(me: Profile, tmp_path: Path) -> None:
    store = Store(":memory:")
    evil = "Data Intern](https://evil.example) <img src=x> | x"
    script = Script(**{evil: {"read": {}}, "Data Intern": {"read": {}}})
    rows = [
        posting(uid="1", title=evil, url="https://example.com/a)b", posted=TODAY),
        posting(uid="2", url="javascript:alert(1)", posted=TODAY, text="Other."),
    ]
    store.save_board("t", "b", rows)
    out = tmp_path / "roles.md"
    assert publish(store, Asker(store, script, 1.0), out, 10, TODAY) == 1
    text = out.read_text()
    assert r"Data Intern\](https://evil.example) \<img src=x\> / x](" in text
    assert "(https://example.com/a%29b)" in text
    assert "javascript:" not in text
    html = page(shortlist([posting(uid="a;id", title="Data Intern")], me, None), {}, TODAY)
    assert "eligible packet &#x27;a;id&#x27;" in html


def test_packet_uses_the_second_reader(me: Profile) -> None:
    phd = {"degree": {"quote": "PhD only", "levels": ["phd"]}}
    script = Script(A={"read": {}, "reread": phd, "match": {"work": "w", "requirements": []},
                       "note": {"note": "Hello.", "fact_ids": []}})  # fmt: skip
    text = prepare(posting(title="A", text="PhD only."), me, asker(script))
    assert "**block** degree" in text


def test_packet_shows_questions_and_only_real_facts(me: Profile) -> None:
    me = me.model_copy(update={"facts": FACTS})
    script = Script(A={
        "read": {},
        "match": {"work": "w", "requirements": [
            {"quote": "You know SQL", "must_have": True, "status": "met", "fact_ids": ["sql"]}]},
        "note": {"note": "I wrote SQL reports.", "fact_ids": ["sql"]},
    })  # fmt: skip
    a, p = asker(script), posting(title="A", text="You know SQL.", locations=["London"])
    row = shortlist([p], me, a, progress=lambda _: None).rows[0]
    assert row.match
    text = render(p, row.decision, row.match, draft(p, me, a), me)
    assert "You need a visa for GB" in text
    assert "1. Wrote SQL reports for 40 sensors." in text
