"""SQLite memory store. One row per memory; superseded memories are kept, marked stale, and linked to what replaced them."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass


SCHEMA = """
create table if not exists memories (
  id integer primary key,
  user_id text not null,
  text text not null,
  slot text not null,
  category text not null,
  scope text not null,          -- 'shared' or 'device:<persona>'
  persona text not null,        -- the device that heard it
  status text not null default 'active',   -- active | stale
  superseded_by integer,
  evidence text not null,
  session_date text not null,
  seen integer not null default 1
);
create index if not exists by_user on memories(user_id, status);
"""


@dataclass
class Memory:
    id: int
    user_id: str
    text: str
    slot: str
    category: str
    scope: str
    persona: str
    status: str
    superseded_by: int | None
    evidence: str
    session_date: str
    seen: int


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)

    def _rows(self, sql: str, args: tuple) -> list[Memory]:
        return [Memory(*r) for r in self.db.execute(sql, args).fetchall()]

    def add(self, m: dict) -> int:
        cur = self.db.execute(
            "insert into memories(user_id,text,slot,category,scope,persona,evidence,session_date) values (?,?,?,?,?,?,?,?)",
            (m["user_id"], m["text"], m["slot"], m["category"], m["scope"], m["persona"], m["evidence"], m["session_date"]),
        )
        return int(cur.lastrowid)

    def touch(self, mem_id: int) -> None:
        self.db.execute("update memories set seen = seen + 1 where id = ?", (mem_id,))

    def supersede(self, old_id: int, new_id: int) -> None:
        self.db.execute("update memories set status='stale', superseded_by=? where id=?", (new_id, old_id))

    def active(self, user_id: str) -> list[Memory]:
        return self._rows("select * from memories where user_id=? and status='active' order by id", (user_id,))

    def all(self, user_id: str) -> list[Memory]:
        return self._rows("select * from memories where user_id=? order by id", (user_id,))

    def visible_to(self, user_id: str, persona: str) -> list[Memory]:
        return [m for m in self.active(user_id) if m.scope in ("shared", f"device:{persona}")]
