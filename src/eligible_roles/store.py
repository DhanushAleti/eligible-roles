"""One SQLite file: postings, AI answers (so nothing is paid for twice) and your applications."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import Posting

_SCHEMA = """
CREATE TABLE IF NOT EXISTS postings (
  uid TEXT PRIMARY KEY, source TEXT NOT NULL, board TEXT NOT NULL, data TEXT NOT NULL,
  first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, closed_at TEXT);
CREATE INDEX IF NOT EXISTS by_board ON postings (source, board);
CREATE TABLE IF NOT EXISTS boards (
  source TEXT, board TEXT, checked_at TEXT NOT NULL, status TEXT NOT NULL,
  PRIMARY KEY (source, board));
CREATE TABLE IF NOT EXISTS answers (
  key TEXT PRIMARY KEY, data TEXT NOT NULL, usd REAL NOT NULL, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS applications (
  uid TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL, at TEXT NOT NULL);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(_SCHEMA)

    def save_board(self, source: str, board: str, postings: Iterable[Posting]) -> None:
        """Record a successful check. Anything we knew from this board and did not see is closed."""
        now = _now()
        with self.db:
            seen = []
            for p in postings:
                seen.append(p.uid)
                self.db.execute(
                    "INSERT INTO postings VALUES (?,?,?,?,?,?,NULL) ON CONFLICT(uid) DO UPDATE SET "
                    "data=excluded.data, last_seen=excluded.last_seen, closed_at=NULL",
                    (p.uid, source, board, p.model_dump_json(), now, now),
                )
            marks = ",".join("?" * len(seen))
            self.db.execute(
                "UPDATE postings SET closed_at=? WHERE source=? AND board=? AND closed_at IS NULL "
                f"AND uid NOT IN ({marks})",
                (now, source, board, *seen),
            )
            self._board(source, board, "ok", now)

    def fail_board(self, source: str, board: str, status: str) -> None:
        """A failed check says nothing about the postings, so they stay open."""
        with self.db:
            self._board(source, board, status, _now())

    def _board(self, source: str, board: str, status: str, now: str) -> None:
        self.db.execute(
            "INSERT OR REPLACE INTO boards VALUES (?,?,?,?)", (source, board, now, status)
        )

    def checked_since(self, cutoff: str) -> set[tuple[str, str]]:
        query = "SELECT source,board FROM boards WHERE status='ok' AND checked_at>=?"
        return set(self.db.execute(query, (cutoff,)))

    def board_status(self) -> dict[tuple[str, str], str]:
        return {
            (s, b): st for s, b, st in self.db.execute("SELECT source,board,status FROM boards")
        }

    def open_postings(self) -> list[Posting]:
        rows = self.db.execute("SELECT data FROM postings WHERE closed_at IS NULL ORDER BY uid")
        return [Posting.model_validate_json(data) for (data,) in rows]

    def get(self, uid: str) -> Posting | None:
        row = self.db.execute("SELECT data FROM postings WHERE uid=?", (uid,)).fetchone()
        return Posting.model_validate_json(row[0]) if row else None

    def answer(self, key: str) -> Any | None:
        row = self.db.execute("SELECT data FROM answers WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_answer(self, key: str, data: Any, usd: float) -> None:
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO answers VALUES (?,?,?,?)",
                (key, json.dumps(data), usd, _now()),
            )

    def track(self, uid: str, status: str, note: str = "") -> None:
        with self.db:
            self.db.execute(
                "INSERT INTO applications VALUES (?,?,?,?)", (uid, status, note, _now())
            )

    def history(self) -> list[tuple[str, str, str, str]]:
        return list(self.db.execute("SELECT uid,status,note,at FROM applications ORDER BY rowid"))
