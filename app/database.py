"""Durable metadata only; bodies and attachment contents never enter SQLite."""

import json
import sqlite3
import time
from pathlib import Path

from app.models import Classification, Email


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, timeout=30)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript("""
            CREATE TABLE IF NOT EXISTS accounts (
                id TEXT PRIMARY KEY, email TEXT NOT NULL, checkpoint REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS processed_messages (
                account_id TEXT NOT NULL REFERENCES accounts(id), message_id TEXT NOT NULL,
                gmail_internal_date INTEGER, subject TEXT, sender TEXT,
                classification_status TEXT NOT NULL DEFAULT 'discovered',
                classification_json TEXT, labels_applied INTEGER NOT NULL DEFAULT 0,
                promotion_checked INTEGER NOT NULL DEFAULT 0,
                trashed INTEGER NOT NULL DEFAULT 0, processed_at REAL, last_error TEXT,
                PRIMARY KEY(account_id, message_id));
            CREATE TABLE IF NOT EXISTS runs (
                id TEXT PRIMARY KEY, started_at REAL NOT NULL, ended_at REAL,
                dry_run INTEGER NOT NULL, status TEXT NOT NULL, recap TEXT,
                report_sent INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS run_account_stats (
                run_id TEXT NOT NULL REFERENCES runs(id), account_id TEXT NOT NULL,
                stats_json TEXT NOT NULL, PRIMARY KEY(run_id, account_id));
            CREATE TABLE IF NOT EXISTS errors (
                id INTEGER PRIMARY KEY, run_id TEXT, account_id TEXT, message_id TEXT,
                stage TEXT NOT NULL, error_type TEXT NOT NULL, created_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)

    def execute(self, sql: str, parameters: tuple = ()):
        with self.connection:
            return self.connection.execute(sql, parameters)

    def ensure_account(self, account, now: float) -> float:
        self.execute(
            "INSERT OR IGNORE INTO accounts VALUES (?, ?, ?)", (account.id, account.email, now)
        )
        row = self.execute("SELECT * FROM accounts WHERE id=?", (account.id,)).fetchone()
        if row["email"].casefold() != account.email.casefold():
            raise ValueError("Account changed: use a separate database for a different mailbox")
        if self.get_setting(f"initial_checkpoint:{account.id}") is None:
            self.set_setting(f"initial_checkpoint:{account.id}", row["checkpoint"])
        return row["checkpoint"]

    def checkpoint(self, account_id: str, value: float):
        self.execute(
            "UPDATE accounts SET checkpoint=MAX(checkpoint, ?) WHERE id=?", (value, account_id)
        )

    def discover(self, account_id: str, message_id: str) -> bool:
        return (
            self.execute(
                "INSERT OR IGNORE INTO processed_messages(account_id,message_id) VALUES (?,?)",
                (account_id, message_id),
            ).rowcount
            == 1
        )

    def pending(self, account_id: str):
        return self.execute(
            "SELECT * FROM processed_messages WHERE account_id=? "
            "AND classification_status != 'complete' ORDER BY rowid",
            (account_id,),
        ).fetchall()

    def security_cleanup_candidates(self, account_id: str, cutoff_ms: float):
        return self.execute(
            "SELECT message_id, gmail_internal_date, subject, classification_json "
            "FROM processed_messages WHERE account_id=? AND classification_status='complete' "
            "AND trashed=0 AND classification_json IS NOT NULL "
            "AND gmail_internal_date < ? ORDER BY gmail_internal_date",
            (account_id, cutoff_ms),
        ).fetchall()

    def message(self, account_id: str, message_id: str):
        return self.execute(
            "SELECT * FROM processed_messages WHERE account_id=? AND message_id=?",
            (account_id, message_id),
        ).fetchone()

    def update_message(self, account_id: str, message_id: str, **fields):
        allowed = {
            "gmail_internal_date",
            "subject",
            "sender",
            "classification_status",
            "classification_json",
            "labels_applied",
            "promotion_checked",
            "trashed",
            "processed_at",
            "last_error",
        }
        if not fields or not fields.keys() <= allowed:
            raise ValueError("Invalid state update")
        assignments = ", ".join(f"{key}=?" for key in fields)
        self.execute(
            f"UPDATE processed_messages SET {assignments} WHERE account_id=? AND message_id=?",
            (*fields.values(), account_id, message_id),
        )

    def classified(self, account_id: str, email: Email, result: Classification):
        self.update_message(
            account_id,
            email.id,
            gmail_internal_date=email.internal_date,
            subject=email.subject,
            sender=email.sender,
            classification_json=result.model_dump_json(),
            classification_status="classified",
            last_error=None,
        )

    def error(self, run_id, account_id, message_id, stage, error):
        # Exception text may contain message bodies, tokens or API URLs. Store only the type.
        kind = type(error).__name__
        self.execute(
            "INSERT INTO errors(run_id,account_id,message_id,stage,error_type,created_at) "
            "VALUES (?,?,?,?,?,?)",
            (run_id, account_id, message_id, stage, kind, time.time()),
        )
        if message_id:
            self.update_message(
                account_id, message_id, classification_status="failed", last_error=f"{stage}:{kind}"
            )

    def get_setting(self, key: str, default=None):
        row = self.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set_setting(self, key: str, value):
        self.execute(
            "INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )

    def latest_run(self):
        return self.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT 1").fetchone()

    def close(self):
        self.connection.close()
