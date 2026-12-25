"""eligible: fetch postings, get a shortlist, prepare a packet, track what happened."""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date
from pathlib import Path

import yaml
from pydantic import ValidationError

from . import boards as board_lists
from .evidence import normal
from .fetch import fetch
from .gate import decide
from .llm import Asker, LLMError, OverBudget, pick_backend
from .match import match
from .models import Profile
from .packet import draft, render
from .pipeline import candidates, shortlist
from .publish import publish
from .reader import read
from .report import page
from .store import Store

STATUSES = ["applied", "assessment", "interview", "offer", "rejected", "withdrawn", "skipped"]


def _profile(home: Path) -> Profile:
    path = home / "profile.yaml"
    if not path.exists():
        sys.exit(f"No profile at {path}. Copy examples/profile.yaml there and edit it.")
    try:
        return Profile.model_validate(yaml.safe_load(path.read_text()))
    except ValidationError as error:
        sys.exit(f"{path} has a problem:\n{error}")


def _latest(store: Store) -> dict[str, str]:
    return {uid: status for uid, status, _, _ in store.history()}


def cmd_boards(args: argparse.Namespace, store: Store) -> None:
    before = board_lists.load(args.boards)
    after = board_lists.merge(before, board_lists.harvest())
    board_lists.save(args.boards, after)
    print({s: f"{len(v)} (+{len(v) - len(before.get(s, []))})" for s, v in after.items()})


def cmd_fetch(args: argparse.Namespace, store: Store) -> None:
    me = _profile(args.home)
    boards = board_lists.load(args.boards)
    tally = fetch(store, boards, me.seeking, fresh_hours=args.fresh_hours)
    print(f"{tally['ok']} boards read, {tally['gone']} gone, {tally['errors']} failed.")
    print(f"{len(store.open_postings())} open postings of the kind you want.")


def cmd_shortlist(args: argparse.Namespace, store: Store) -> None:
    me = _profile(args.home)
    todo = candidates(store.open_postings(), me, date.today())
    print(f"{len(todo)} postings fit your titles; reading {min(len(todo), args.limit)}.")
    asker = None if args.no_ai else Asker(store, pick_backend(args.backend), args.budget)
    result = shortlist(todo[: args.limit], me, asker, args.match)
    out = args.home / "shortlist.html"
    out.write_text(page(result, _latest(store), date.today()))
    can = sum(r.decision.outcome == "pass" for r in result.rows)
    print(
        f"Can apply: {can}. Ask first: {len(result.rows) - can}. Ruled out: {len(result.blocked)}."
    )
    if result.unread:
        print(f"Not read: {len(result.unread)} ({result.unread[0][1]})")
    if asker:
        print(f"New AI use this run: ${asker.spent:.2f} at list price.")
    print(f"Open {out}")


def cmd_packet(args: argparse.Namespace, store: Store) -> None:
    me = _profile(args.home)
    posting = store.get(args.uid)
    if not posting:
        sys.exit(f"No posting with id {args.uid}")
    asker = Asker(store, pick_backend(args.backend), args.budget)
    checked = read(posting, asker)
    decision = decide(posting, checked.reading, me, checked.doubts)
    text = render(posting, decision, match(posting, me, asker), draft(posting, me, asker), me)
    slug = re.sub(r"[^a-z0-9]+", "-", normal(f"{posting.company} {posting.title}")).strip("-")
    out = args.home / "packets" / f"{slug[:80]}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(f"Wrote {out}. Nothing was sent.")


def cmd_track(args: argparse.Namespace, store: Store) -> None:
    if not store.get(args.uid):
        sys.exit(f"No posting with id {args.uid}")
    store.track(args.uid, args.status, args.note)
    print(f"{args.uid}: {args.status}")


def cmd_status(args: argparse.Namespace, store: Store) -> None:
    latest = _latest(store)
    if not latest:
        sys.exit("Nothing tracked yet. Use: eligible track <id> applied")
    ever: dict[str, set[str]] = {}
    for uid, status, _, _ in store.history():
        ever.setdefault(status, set()).add(uid)
    for status in STATUSES:
        print(f"{status:<11} {len(ever.get(status, ()))}")
    for uid, status in latest.items():
        posting = store.get(uid)
        print(
            f"- {status}: {posting.company if posting else uid}, {posting.title if posting else ''}"
        )


def cmd_publish(args: argparse.Namespace, store: Store) -> None:
    asker = Asker(store, pick_backend(args.backend), args.budget)
    count = publish(store, asker, args.out, args.limit, date.today())
    print(f"Wrote {count} roles to {args.out}. New AI use: ${asker.spent:.2f} at list price.")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="eligible", description=__doc__)
    p.add_argument("--home", type=Path, default=Path("private"), help="your private folder")
    p.add_argument("--boards", type=Path, default=Path("data/boards.json"))
    sub = p.add_subparsers(dest="command", required=True)

    def ai(name: str, help_text: str, budget: float) -> argparse.ArgumentParser:
        s = sub.add_parser(name, help=help_text)
        s.add_argument("--budget", type=float, default=budget, help="stop at this many USD")
        s.add_argument("--backend", choices=["auto", "claude-code", "api"], default="auto")
        return s

    sub.add_parser("boards", help="find more company boards").set_defaults(run=cmd_boards)
    s = sub.add_parser("fetch", help="read every board")
    s.add_argument("--fresh-hours", type=float, default=12, help="skip boards read this recently")
    s.set_defaults(run=cmd_fetch)
    s = ai("shortlist", "read, check and rank postings", 3.0)
    s.add_argument("--limit", type=int, default=300, help="most postings to read")
    s.add_argument("--match", type=int, default=40, help="how many to compare with your facts")
    s.add_argument("--no-ai", action="store_true", help="patterns only; misses a lot")
    s.set_defaults(run=cmd_shortlist)
    s = ai("packet", "prepare one application; sends nothing", 1.0)
    s.add_argument("uid")
    s.set_defaults(run=cmd_packet)
    s = sub.add_parser("track", help="record what happened")
    s.add_argument("uid")
    s.add_argument("status", choices=STATUSES)
    s.add_argument("--note", default="")
    s.set_defaults(run=cmd_track)
    sub.add_parser("status", help="your applications so far").set_defaults(run=cmd_status)
    s = ai("publish", "write the public list; uses nothing from your profile", 3.0)
    s.add_argument("--out", type=Path, default=Path("OPEN_ROLES.md"))
    s.add_argument("--limit", type=int, default=600)
    s.set_defaults(run=cmd_publish)
    return p


def main() -> None:
    args = parser().parse_args()
    try:
        args.run(args, Store(args.home / "roles.db"))
    except (LLMError, OverBudget) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
