"""Score readers against 40 postings that were labelled before any reader saw them.

    uv run python evaluation/evaluate.py score test           # needs only the files in this folder
    uv run python evaluation/evaluate.py predict test haiku   # needs private/roles.db and a login

`dev` was used to fix the prompt and rules. `test` was labelled afterwards and scored once.

Posting texts belong to the companies, so the repository keeps links, hashes and labels, not texts.
"""

from __future__ import annotations

import hashlib
import json
import math
import sys
from collections import Counter
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

from eligible_roles.gate import decide
from eligible_roles.llm import READ_MODEL, Asker, ClaudeCode, in_parallel
from eligible_roles.models import Outcome, Posting, Profile, Reading
from eligible_roles.reader import Checked, read, read_with_patterns
from eligible_roles.store import Store

HERE = Path(__file__).parent
MODELS = {"haiku": READ_MODEL, "opus": "claude-opus-5-6"}
PATTERN_FIELDS = {"degree", "graduation", "experience", "work_auth", "gpa"}
FIELDS = list(Reading.model_fields)

# Invented people. The rules are the same for all of them; the answers are not.
PEOPLE = {
    "bachelor's student in India, 2028": Profile(
        country="IN", authorized_in=["IN"], citizen_of=["IN"], level="bachelor",
        field="Chemical Engineering", field_aliases=["engineering", "stem"], graduates="2028-05",
        available_from=date(2027, 5, 20), available_until=date(2027, 7, 31),
        languages=["English", "Hindi"], gpa=8, gpa_scale=10),
    "master's student in the US, citizen, 2027": Profile(
        country="US", authorized_in=["US"], citizen_of=["US"], level="master",
        field="Computer Science", field_aliases=["stem", "engineering"], graduates="2027-12",
        available_from=date(2027, 5, 15), available_until=date(2027, 8, 31), gpa=3.6, gpa_scale=4),
    "PhD student in Germany, 2028": Profile(
        country="DE", authorized_in=["DE", "FR", "NL", "BE", "PL", "DK", "HU"], citizen_of=["DE"],
        level="phd", field="Physics", field_aliases=["stem"], graduates="2028-09",
        available_from=date(2027, 3, 1), available_until=date(2027, 9, 30),
        languages=["English", "German"], gpa=3.7, gpa_scale=4),
}  # fmt: skip


def months(a: str | None, b: str | None, slack: int) -> bool:
    if a is None or b is None:
        return a is b
    (ya, ma), (yb, mb) = ((int(x) for x in v.split("-")[:2]) for v in (a, b))
    return abs((ya * 12 + ma) - (yb * 12 + mb)) <= slack


def _names_agree(a: list[str], b: list[str]) -> bool:
    def short(x: str) -> str:
        return " ".join(x.lower().replace("mathematics", "math").replace("maths", "math").split())

    def covered(xs: list[str], ys: list[str]) -> bool:
        return all(any(short(x) in short(y) or short(y) in short(x) for y in ys) for x in xs)

    return covered(a, b) and covered(b, a)


SAME: dict[str, Callable[[Any, Any], bool]] = {
    "degree": lambda a, b: set(a["levels"]) == set(b["levels"]),
    "graduation": lambda a, b: (
        months(a["earliest"], b["earliest"], 2) and months(a["latest"], b["latest"], 2)
    ),
    "experience": lambda a, b: abs(a["min_years"] - b["min_years"]) < 0.1,
    "work_auth": lambda a, b: a["policy"] == b["policy"],
    "field": lambda a, b: (
        a["allows_related"] == b["allows_related"] and _names_agree(a["names"], b["names"])
    ),
    "duration": lambda a, b: abs(a["min_weeks"] - b["min_weeks"]) <= 1,
    "start": lambda a, b: (
        months(a["earliest"], b["earliest"], 1) and months(a["latest"], b["latest"], 1)
    ),
    "gpa": lambda a, b: abs(a["minimum"] / a["scale"] - b["minimum"] / b["scale"]) < 0.01,
    "language": lambda a, b: (
        {x.lower() for x in a["required"]} == {x.lower() for x in b["required"]}
    ),
    "remote": lambda a, b: set(a["countries"]) == set(b["countries"]),
    "school": lambda a, b: (
        set(a["countries"]) == set(b["countries"]) and _names_agree(a["names"], b["names"])
    ),
}


def grade(name: str, item: dict[str, Any], got: dict[str, Any] | None) -> str:
    """right, invented (nothing was stated), missed, wrong (stated, but misread) or silent."""
    accepted = [item["labels"].get(name), *item["also_ok"].get(name, [])]
    if any(got is a or (got and a and SAME[name](a, got)) for a in accepted):
        return "right" if got else "silent"
    if item["labels"].get(name) is None:
        return "invented"
    return "wrong" if got else "missed"


def wilson(hits: int, n: int) -> str:
    if not n:
        return "n/a"
    z, p = 1.96, hits / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return f"{hits}/{n} = {p:.0%} ({max(0, mid - half):.0%}-{min(1, mid + half):.0%})"


def as_reading(claims: dict[str, Any]) -> Reading:
    return Reading.model_validate({k: v | {"quote": "label"} for k, v in claims.items() if v})


def truths(item: dict[str, Any]) -> list[Reading]:
    """The labelled reading, and one more for each other wording we agreed to accept."""
    base = item["labels"]
    others = [base | {k: v} for k, vs in item["also_ok"].items() for v in vs]
    return [as_reading(x) for x in (base, *others)]


def score(folder: Path) -> None:
    items = json.loads((folder / "labels.json").read_text())
    names = [f.stem.split("_")[1] for f in sorted(folder.glob("predictions_*.json"))]
    by_name: dict[str, dict[str, Any]] = {}
    for name in names:
        preds = json.loads((folder / f"predictions_{name}.json").read_text())
        scope = [f for f in FIELDS if name != "patterns" or f in PATTERN_FIELDS]
        print(f"\n## {name}")
        print("field        right wrong missed invented silent")
        total: Counter[str] = Counter()
        for f in scope:
            c = Counter(grade(f, i, preds[i["uid"]]["claims"].get(f)) for i in items)
            total += c
            print(f"{f:<12}" + "".join(f"{c[k]:>7}" for k in KINDS))
        said = total["right"] + total["wrong"] + total["invented"]
        stated = total["right"] + total["wrong"] + total["missed"]
        print("claims made that are correct:", wilson(total["right"], said))
        print("stated requirements found   :", wilson(total["right"], stated))
        by_name[name] = preds
        decisions(items, lambda p, me, preds=preds: _decide(p, me, preds))
    if {"haiku", "opus"} <= by_name.keys():
        print("\n## haiku reads all, opus re-reads what haiku does not block (what the tool does)")

        def both(p: Posting, me: Profile) -> Outcome:
            first = _decide(p, me, by_name["haiku"])
            return first if first is Outcome.BLOCK else _decide(p, me, by_name["opus"])

        decisions(items, both)


def _decide(p: Posting, me: Profile, preds: dict[str, Any]) -> Outcome:
    got = preds[p.uid]
    return decide(p, as_reading(got["claims"]), me, got["doubts"]).outcome


def decisions(items: list[dict[str, Any]], ours_for: Callable[..., Outcome]) -> None:
    block = Outcome.BLOCK
    for who, me in PEOPLE.items():
        tally: Counter[str] = Counter()
        for i in items:
            p = Posting.model_validate(i["posting"] | {"text": ""})
            ours = ours_for(p, me)
            ok = {decide(p, r, me).outcome for r in truths(i)}
            tally["same"] += ours in ok
            tally["wrongly blocked"] += ours is block and block not in ok
            tally["block missed"] += ok == {block} and ours is not block
            tally["block missed, said pass"] += ok == {block} and ours is Outcome.PASS
            tally["truly blocked"] += ok == {block}
            tally["truly open"] += block not in ok
        print(
            f"{who}: same decision {wilson(tally['same'], len(items))}; "
            f"wrongly blocked {tally['wrongly blocked']}/{tally['truly open']}; "
            f"blocks missed {tally['block missed']}/{tally['truly blocked']} "
            f"({tally['block missed, said pass']} shown as a pass)"
        )


KINDS = ["right", "wrong", "missed", "invented", "silent"]


def predict(folder: Path, name: str) -> None:
    store = Store(HERE.parent / "private" / "roles.db")
    items = json.loads((folder / "labels.json").read_text())
    postings = [p for i in items if (p := store.get(i["uid"]))]
    for item, p in zip(items, postings, strict=True):
        item["posting"] = p.model_dump(mode="json", exclude={"text"})
        item["sha256"] = hashlib.sha256(p.document().encode()).hexdigest()
    (folder / "labels.json").write_text(json.dumps(items, indent=1, ensure_ascii=False) + "\n")

    results: dict[str, Checked] = {}
    if name == "patterns":
        results = {p.uid: read_with_patterns(p) for p in postings}
    else:
        asker = Asker(store, ClaudeCode(), 2.0)
        for p, got in in_parallel(lambda p: read(p, asker, MODELS[name]), postings):
            if isinstance(got, Exception):
                raise SystemExit(f"{p.uid}: {got}")
            results[p.uid] = got
        print(f"list price: ${asker.spent:.3f}")
    out = {
        p.uid: {
            "claims": {
                k: {a: b for a, b in v.items() if a != "quote"}
                for k, v in results[p.uid].reading.model_dump().items()
                if v
            },
            "doubts": results[p.uid].doubts,
        }
        for p in postings
    }
    path = folder / f"predictions_{name}.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    command, folder, *rest = sys.argv[1:]
    predict(HERE / folder, *rest) if command == "predict" else score(HERE / folder)
