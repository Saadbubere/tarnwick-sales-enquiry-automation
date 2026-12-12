"""SQLite persistence for enquiries, drafts and processing history."""
from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .models import DraftStatus, EmailDraft, Enquiry

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS enquiries (
    id TEXT PRIMARY KEY,
    message_id TEXT UNIQUE,
    channel TEXT,
    received_at TEXT,
    category TEXT,
    status TEXT,
    outcome TEXT,
    assignee_key TEXT,
    urgency TEXT,
    needs_review INTEGER,
    customer_email TEXT,
    data TEXT NOT NULL,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS drafts (
    id TEXT PRIMARY KEY,
    enquiry_id TEXT NOT NULL REFERENCES enquiries(id),
    status TEXT,
    created_at TEXT,
    data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jms_customers (
    id TEXT PRIMARY KEY, name TEXT, company TEXT, email TEXT, phone TEXT, created_by TEXT DEFAULT 'seed'
);
CREATE TABLE IF NOT EXISTS jms_sites (
    id TEXT PRIMARY KEY, customer_id TEXT REFERENCES jms_customers(id), address TEXT, postcode TEXT
);
CREATE TABLE IF NOT EXISTS jms_leads (
    ref TEXT PRIMARY KEY, enquiry_id TEXT UNIQUE, customer_id TEXT, site_id TEXT, assignee TEXT,
    service_type TEXT, summary TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_enq_email ON enquiries(customer_email);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._mem_conn: sqlite3.Connection | None = None
        with self.conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        if self.path == ":memory:":
            if self._mem_conn is None:
                self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
                self._mem_conn.row_factory = sqlite3.Row
            yield self._mem_conn
            self._mem_conn.commit()
            return
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        except Exception:
            c.rollback()
            raise
        finally:
            c.close()

    # -------------------------------------------------------------- enquiries
    def save_enquiry(self, enq: Enquiry) -> None:
        ex = enq.extracted
        with self.conn() as c:
            c.execute(
                """INSERT INTO enquiries (id, message_id, channel, received_at, category, status, outcome, assignee_key,
                       urgency, needs_review, customer_email, data, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)
                   ON CONFLICT(id) DO UPDATE SET status=excluded.status, outcome=excluded.outcome,
                       assignee_key=excluded.assignee_key, urgency=excluded.urgency, needs_review=excluded.needs_review,
                       customer_email=excluded.customer_email, category=excluded.category, data=excluded.data,
                       updated_at=CURRENT_TIMESTAMP""",
                (
                    enq.id, enq.message.id, enq.message.channel.value, enq.message.received_at.isoformat(),
                    enq.classification.category.value, enq.status.value, enq.outcome.value,
                    enq.routing.assignee_key if enq.routing else None,
                    ex.urgency.value if ex else None, int(enq.needs_review),
                    (ex.email if ex else None) or enq.message.sender_email,
                    enq.model_dump_json(),
                ),
            )

    def message_exists(self, message_id: str) -> bool:
        with self.conn() as c:
            return c.execute("SELECT 1 FROM enquiries WHERE message_id=?", (message_id,)).fetchone() is not None

    def get_enquiry(self, enquiry_id: str) -> Enquiry | None:
        with self.conn() as c:
            row = c.execute("SELECT data FROM enquiries WHERE id=?", (enquiry_id,)).fetchone()
        return Enquiry.model_validate_json(row["data"]) if row else None

    def list_enquiries(self) -> list[Enquiry]:
        with self.conn() as c:
            rows = c.execute("SELECT data FROM enquiries ORDER BY received_at DESC").fetchall()
        return [Enquiry.model_validate_json(r["data"]) for r in rows]

    def enquiries_by_email(self, email: str, exclude_id: str | None = None) -> list[Enquiry]:
        with self.conn() as c:
            rows = c.execute(
                "SELECT data FROM enquiries WHERE customer_email=? AND id != ? AND category != 'spam_irrelevant'",
                (email.lower(), exclude_id or ""),
            ).fetchall()
        return [Enquiry.model_validate_json(r["data"]) for r in rows]

    # -------------------------------------------------------------- drafts
    def save_draft(self, d: EmailDraft) -> None:
        with self.conn() as c:
            c.execute(
                """INSERT INTO drafts (id, enquiry_id, status, created_at, data) VALUES (?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET status=excluded.status, data=excluded.data""",
                (d.id, d.enquiry_id, d.status.value, d.created_at.isoformat(), d.model_dump_json()),
            )

    def list_drafts(self, status: DraftStatus | None = None) -> list[EmailDraft]:
        q, args = "SELECT data FROM drafts", ()
        if status:
            q, args = q + " WHERE status=?", (status.value,)
        with self.conn() as c:
            rows = c.execute(q + " ORDER BY created_at DESC", args).fetchall()
        return [EmailDraft.model_validate_json(r["data"]) for r in rows]

    def drafts_for(self, enquiry_id: str) -> list[EmailDraft]:
        with self.conn() as c:
            rows = c.execute("SELECT data FROM drafts WHERE enquiry_id=? ORDER BY created_at", (enquiry_id,)).fetchall()
        return [EmailDraft.model_validate_json(r["data"]) for r in rows]

    def get_draft(self, draft_id: str) -> EmailDraft | None:
        with self.conn() as c:
            row = c.execute("SELECT data FROM drafts WHERE id=?", (draft_id,)).fetchone()
        return EmailDraft.model_validate_json(row["data"]) if row else None

    # -------------------------------------------------------------- admin
    def reset(self) -> None:
        with self.conn() as c:
            for t in ("drafts", "enquiries", "jms_leads", "jms_sites", "jms_customers"):
                c.execute(f"DELETE FROM {t}")
