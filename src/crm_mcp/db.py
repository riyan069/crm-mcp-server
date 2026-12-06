"""All database access lives here (plain sqlite3, no ORM).

Rules followed in every function:
  * SQL is parameterized ("?" placeholders) -- user input is never pasted into SQL.
  * Results are plain dicts, easy to return from an MCP tool.
  * Result sizes are capped with LIMIT.
  * Business problems raise CRMError with a readable message.
"""

import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator, Optional

from .models import STAGES


class CRMError(Exception):
    """A problem the user/assistant can understand and fix (shown without a stack trace)."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS contacts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    email      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    company    TEXT,
    phone      TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deals (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER NOT NULL REFERENCES contacts(id),
    title      TEXT NOT NULL,
    value      REAL NOT NULL DEFAULT 0,
    stage      TEXT NOT NULL DEFAULT 'New',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER REFERENCES contacts(id),
    deal_id    INTEGER REFERENCES deals(id),
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL,
    CHECK (contact_id IS NOT NULL OR deal_id IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS tasks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id INTEGER NOT NULL REFERENCES contacts(id),
    title      TEXT NOT NULL,
    due_date   TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_deals_stage ON deals(stage);
CREATE INDEX IF NOT EXISTS idx_tasks_due ON tasks(due_date);
"""


def db_path() -> str:
    """Read the path at call time so tests can point it at a temp file."""
    return os.environ.get("CRM_DB_PATH", "data/crm.db")


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open a short-lived connection; commit on success, roll back on error."""
    path = db_path()
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _rows(cursor: sqlite3.Cursor) -> list[dict]:
    return [dict(r) for r in cursor.fetchall()]


def _escape_like(text: str) -> str:
    """Make %, _ and \\ in user text match literally inside LIKE."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---------------------------------------------------------------- contacts
def add_contact(name: str, email: str, company: Optional[str], phone: Optional[str]) -> dict:
    with connect() as conn:
        try:
            cur = conn.execute(
                "INSERT INTO contacts (name, email, company, phone, created_at) VALUES (?, ?, ?, ?, ?)",
                (name, email, company, phone, _now()),
            )
        except sqlite3.IntegrityError:
            raise CRMError(f"A contact with email '{email}' already exists.")
        return get_contact(cur.lastrowid, conn)


def get_contact(contact_id: int, conn: Optional[sqlite3.Connection] = None) -> dict:
    def _get(c: sqlite3.Connection) -> dict:
        row = c.execute("SELECT * FROM contacts WHERE id = ?", (contact_id,)).fetchone()
        if row is None:
            raise CRMError(f"Contact {contact_id} not found.")
        return dict(row)

    if conn is not None:
        return _get(conn)
    with connect() as c:
        return _get(c)


def search_contacts(query: str, limit: int) -> list[dict]:
    pattern = f"%{_escape_like(query)}%"
    with connect() as conn:
        cur = conn.execute(
            """SELECT * FROM contacts
               WHERE name LIKE ? ESCAPE '\\' OR email LIKE ? ESCAPE '\\' OR company LIKE ? ESCAPE '\\'
               ORDER BY name LIMIT ?""",
            (pattern, pattern, pattern, limit),
        )
        return _rows(cur)


# ------------------------------------------------------------------- deals
def get_deal(deal_id: int, conn: sqlite3.Connection) -> dict:
    row = conn.execute("SELECT * FROM deals WHERE id = ?", (deal_id,)).fetchone()
    if row is None:
        raise CRMError(f"Deal {deal_id} not found.")
    return dict(row)


def create_deal(contact_id: int, title: str, value: float, stage: str) -> dict:
    _check_stage(stage)
    with connect() as conn:
        get_contact(contact_id, conn)  # raises if the contact does not exist
        now = _now()
        cur = conn.execute(
            "INSERT INTO deals (contact_id, title, value, stage, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (contact_id, title, value, stage, now, now),
        )
        return get_deal(cur.lastrowid, conn)


def move_deal_stage(deal_id: int, stage: str) -> dict:
    _check_stage(stage)
    with connect() as conn:
        old = get_deal(deal_id, conn)
        conn.execute("UPDATE deals SET stage = ?, updated_at = ? WHERE id = ?", (stage, _now(), deal_id))
        new = get_deal(deal_id, conn)
        new["previous_stage"] = old["stage"]
        return new


def _check_stage(stage: str) -> None:
    # Second line of defence (pydantic already checks it in the tools).
    if stage not in STAGES:
        raise CRMError(f"Invalid stage '{stage}'. Allowed stages: {', '.join(STAGES)}.")


def pipeline_summary() -> list[dict]:
    """Deal count and total value for every stage (stages with no deals show 0)."""
    with connect() as conn:
        found = {
            r["stage"]: r
            for r in conn.execute("SELECT stage, COUNT(*) AS n, COALESCE(SUM(value), 0) AS total FROM deals GROUP BY stage")
        }
    return [
        {"stage": s, "deal_count": found[s]["n"] if s in found else 0, "total_value": round(found[s]["total"], 2) if s in found else 0.0}
        for s in STAGES
    ]


def list_stale_deals(days: int, limit: int) -> list[dict]:
    """Open deals (not Won/Lost) with no stage change in the last `days` days."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with connect() as conn:
        cur = conn.execute(
            """SELECT d.*, c.name AS contact_name FROM deals d JOIN contacts c ON c.id = d.contact_id
               WHERE d.stage NOT IN ('Won', 'Lost') AND d.updated_at < ?
               ORDER BY d.updated_at ASC LIMIT ?""",
            (cutoff, limit),
        )
        return _rows(cur)


# ------------------------------------------------------------- notes/tasks
def add_note(contact_id: Optional[int], deal_id: Optional[int], text: str) -> dict:
    with connect() as conn:
        if deal_id is not None:
            get_deal(deal_id, conn)
        if contact_id is not None:
            get_contact(contact_id, conn)
        cur = conn.execute(
            "INSERT INTO notes (contact_id, deal_id, text, created_at) VALUES (?, ?, ?, ?)",
            (contact_id, deal_id, text, _now()),
        )
        return dict(conn.execute("SELECT * FROM notes WHERE id = ?", (cur.lastrowid,)).fetchone())


def add_task(contact_id: int, title: str, due_date: str) -> dict:
    with connect() as conn:
        get_contact(contact_id, conn)
        cur = conn.execute(
            "INSERT INTO tasks (contact_id, title, due_date, created_at) VALUES (?, ?, ?, ?)",
            (contact_id, title, due_date, _now()),
        )
        return dict(conn.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone())


def list_tasks_due(on_or_before: Optional[str], limit: int) -> list[dict]:
    """Tasks due on or before the given date (default: today). Overdue ones come first."""
    cutoff = on_or_before or date.today().isoformat()
    with connect() as conn:
        cur = conn.execute(
            """SELECT t.*, c.name AS contact_name FROM tasks t JOIN contacts c ON c.id = t.contact_id
               WHERE t.due_date <= ? ORDER BY t.due_date ASC, t.id ASC LIMIT ?""",
            (cutoff, limit),
        )
        return _rows(cur)
