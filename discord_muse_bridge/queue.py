from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .util import extract_links


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Message:
    discord_message_id: str
    author_id: str
    channel_id: str
    reply_channel_id: str | None
    content: str
    attachments: list[dict[str, Any]]
    links: list[dict[str, Any]]
    status: str
    created_at: str
    reply_text: str | None = None
    reply_files: list[str] | None = None
    reply_status: str = "none"
    send_attempts: int = 0
    error: str | None = None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Message":
        return cls(
            discord_message_id=row["discord_message_id"],
            author_id=row["author_id"],
            channel_id=row["channel_id"],
            reply_channel_id=row["reply_channel_id"]
            if "reply_channel_id" in row.keys()
            else None,
            content=row["content"],
            attachments=json.loads(row["attachments_json"] or "[]"),
            links=json.loads(row["links_json"] or "[]")
            if "links_json" in row.keys()
            else [],
            status=row["status"],
            created_at=row["created_at"],
            reply_text=row["reply_text"],
            reply_files=json.loads(row["reply_files_json"] or "[]"),
            reply_status=row["reply_status"],
            send_attempts=row["send_attempts"],
            error=row["error"],
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "discord_message_id": self.discord_message_id,
            "author_id": self.author_id,
            "channel_id": self.channel_id,
            "reply_channel_id": self.reply_channel_id,
            "content": self.content,
            "attachments": self.attachments,
            "links": self.links,
            "status": self.status,
            "created_at": self.created_at,
            "reply_text": self.reply_text,
            "reply_files": self.reply_files or [],
            "reply_status": self.reply_status,
            "send_attempts": self.send_attempts,
            "error": self.error,
        }


class BridgeQueue:
    """SQLite queue shared by the Discord bot process and the Muse worker.

    The bot only writes inbound DM rows and sends completed replies. The
    Muse worker claims rows, does the actual work with its normal tools, and
    stores the reply back here. Message IDs make both sides idempotent.
    """

    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    discord_message_id TEXT PRIMARY KEY,
                    author_id TEXT NOT NULL,
                    channel_id TEXT NOT NULL,
                    reply_channel_id TEXT,
                    content TEXT NOT NULL,
                    attachments_json TEXT NOT NULL DEFAULT '[]',
                    links_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    claimed_at TEXT,
                    reply_text TEXT,
                    reply_files_json TEXT NOT NULL DEFAULT '[]',
                    reply_status TEXT NOT NULL DEFAULT 'none',
                    send_attempts INTEGER NOT NULL DEFAULT 0,
                    sent_at TEXT,
                    error TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_status_created "
                "ON messages(status, created_at)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_reply_status "
                "ON messages(reply_status, created_at)"
            )
            columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(messages)").fetchall()
            }
            if "links_json" not in columns:
                conn.execute(
                    "ALTER TABLE messages "
                    "ADD COLUMN links_json TEXT NOT NULL DEFAULT '[]'"
                )
            if "reply_channel_id" not in columns:
                conn.execute(
                    "ALTER TABLE messages ADD COLUMN reply_channel_id TEXT"
                )
            if "reply_claimed_at" not in columns:
                conn.execute(
                    "ALTER TABLE messages ADD COLUMN reply_claimed_at TEXT"
                )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )

    def enqueue(
        self,
        *,
        discord_message_id: str,
        author_id: str,
        channel_id: str,
        content: str,
        attachments: list[dict[str, Any]] | None = None,
        links: list[dict[str, Any]] | None = None,
        reply_channel_id: str | None = None,
    ) -> bool:
        """Insert an inbound DM. Returns False for a duplicate message ID."""
        if links is None:
            links = extract_links(content)
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO messages (
                    discord_message_id, author_id, channel_id, reply_channel_id,
                    content, attachments_json, links_json, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    str(discord_message_id),
                    str(author_id),
                    str(channel_id),
                    str(reply_channel_id) if reply_channel_id else None,
                    content,
                    json.dumps(attachments or []),
                    json.dumps(links),
                    _now(),
                ),
            )
            return cur.rowcount == 1

    def merge_pending(
        self,
        *,
        author_id: str,
        channel_id: str,
        content: str,
        attachments: list[dict[str, Any]] | None = None,
        window_seconds: float = 8.0,
    ) -> bool:
        """Append a rapid follow-up to a still-pending message in one channel.

        Token-saving mode: several short Discord messages sent in a burst
        become one Muse task instead of waking Muse once per bubble.
        """
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=window_seconds)).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM messages WHERE status='pending' AND author_id=? "
                "AND channel_id=? AND created_at>=? ORDER BY created_at DESC LIMIT 1",
                (str(author_id), str(channel_id), cutoff),
            ).fetchone()
            if row is None:
                return False
            old_attachments = json.loads(row["attachments_json"] or "[]")
            old_links = json.loads(row["links_json"] or "[]")
            merged = (row["content"].rstrip() + "\n" + content.strip()).strip()
            conn.execute(
                "UPDATE messages SET content=?, attachments_json=?, links_json=? "
                "WHERE discord_message_id=? AND status='pending'",
                (
                    merged,
                    json.dumps(old_attachments + (attachments or [])),
                    json.dumps(old_links + extract_links(content)),
                    row["discord_message_id"],
                ),
            )
            return True

    def pending_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM messages WHERE status='pending'"
            ).fetchone()
            return int(row["n"])

    def list_pending(self, limit: int = 20) -> list[Message]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE status='pending' "
                "ORDER BY created_at ASC LIMIT ?",
                (limit,),
            ).fetchall()
            return [Message.from_row(row) for row in rows]

    def get(self, discord_message_id: str) -> Message | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM messages WHERE discord_message_id=?",
                (str(discord_message_id),),
            ).fetchone()
            return Message.from_row(row) if row else None

    def claim_next(self) -> Message | None:
        """Atomically claim the oldest pending message."""
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM messages WHERE status='pending' "
                "ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE messages SET status='claimed', claimed_at=? "
                "WHERE discord_message_id=? AND status='pending'",
                (_now(), row["discord_message_id"]),
            )
            claimed = conn.execute(
                "SELECT * FROM messages WHERE discord_message_id=?",
                (row["discord_message_id"],),
            ).fetchone()
            return Message.from_row(claimed)

    def claim(self, discord_message_id: str) -> Message | None:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE messages SET status='claimed', claimed_at=? "
                "WHERE discord_message_id=? AND status='pending'",
                (_now(), str(discord_message_id)),
            )
            if cur.rowcount != 1:
                return None
        return self.get(discord_message_id)

    def complete(
        self,
        discord_message_id: str,
        reply_text: str,
        reply_files: list[str] | None = None,
    ) -> Message:
        if not reply_text.strip() and not reply_files:
            raise ValueError("reply_text or reply_files is required")
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE messages
                SET status='done', reply_text=?, reply_files_json=?,
                    reply_status='pending', error=NULL
                WHERE discord_message_id=? AND status IN ('claimed','pending','failed')
                """,
                (
                    reply_text,
                    json.dumps(reply_files or []),
                    str(discord_message_id),
                ),
            )
            if cur.rowcount != 1:
                raise KeyError(f"message not claimable/completable: {discord_message_id}")
        message = self.get(discord_message_id)
        assert message is not None
        return message

    def fail(self, discord_message_id: str, error: str, *, reply_text: str | None = None) -> Message:
        """Mark work failed. If reply_text is given, still send it to the user."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE messages
                SET status='failed', error=?, reply_text=?,
                    reply_status=CASE WHEN ? IS NULL THEN 'none' ELSE 'pending' END
                WHERE discord_message_id=?
                """,
                (error[:2000], reply_text, reply_text, str(discord_message_id)),
            )
            if cur.rowcount != 1:
                raise KeyError(f"message not found: {discord_message_id}")
        message = self.get(discord_message_id)
        assert message is not None
        return message

    def list_outbox(self, limit: int = 20, max_attempts: int = 5) -> list[Message]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages WHERE reply_status='pending' "
                "AND send_attempts < ? ORDER BY created_at ASC LIMIT ?",
                (max_attempts, limit),
            ).fetchall()
            return [Message.from_row(row) for row in rows]

    def claim_outbox(
        self, limit: int = 20, max_attempts: int = 5, stale_seconds: float = 180.0
    ) -> list[Message]:
        """Atomically claim pending replies for exactly one sender.

        The background poller and a worker's one-shot poll can run at the
        same moment. Listing the outbox without claiming let both see the
        same pending reply and send identical duplicates before either
        marked it sent. A claim left by a crashed sender is reclaimed
        after ``stale_seconds``.
        """
        stale_before = (
            datetime.now(timezone.utc) - timedelta(seconds=stale_seconds)
        ).isoformat()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE messages SET reply_status='pending', "
                "reply_claimed_at=NULL WHERE reply_status='sending' "
                "AND (reply_claimed_at IS NULL OR reply_claimed_at < ?)",
                (stale_before,),
            )
            rows = conn.execute(
                "SELECT * FROM messages WHERE reply_status='pending' "
                "AND send_attempts < ? ORDER BY created_at ASC LIMIT ?",
                (max_attempts, limit),
            ).fetchall()
            claimed_at = _now()
            for row in rows:
                conn.execute(
                    "UPDATE messages SET reply_status='sending', "
                    "reply_claimed_at=? WHERE discord_message_id=? "
                    "AND reply_status='pending'",
                    (claimed_at, row["discord_message_id"]),
                )
            return [Message.from_row(row) for row in rows]

    def mark_sent(self, discord_message_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE messages SET reply_status='sent', sent_at=?, "
                "reply_claimed_at=NULL, error=NULL "
                "WHERE discord_message_id=?",
                (_now(), str(discord_message_id)),
            )

    def mark_send_failed(self, discord_message_id: str, error: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE messages SET send_attempts=send_attempts+1, "
                "reply_status='pending', reply_claimed_at=NULL, error=? "
                "WHERE discord_message_id=?",
                (error[:2000], str(discord_message_id)),
            )

    # -- Control-panel state -------------------------------------------------
    # These methods back the Discord DM control commands (!status, !pause,
    # !cancel, ...). They only control the bridge queue. They cannot approve
    # Muse actions, payments, sign-ins, or permission prompts.

    def get_meta(self, key: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM meta WHERE key=?", (key,)
            ).fetchone()
            return row["value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def is_paused(self) -> bool:
        return self.get_meta("paused") == "1"

    def set_paused(self, paused: bool) -> bool:
        self.set_meta("paused", "1" if paused else "0")
        return paused

    def hook_pending_count(
        self, *, quiet_seconds: float = 3.0, max_wait_seconds: float = 8.0
    ) -> int:
        """Pending count for the Muse hook; zero while paused or batching.

        Token-saving mode waits only until the user has been quiet for
        ``quiet_seconds`` (3s), and never holds the oldest message longer
        than ``max_wait_seconds`` (8s).
        """
        if self.is_paused():
            return 0
        pending = self.list_pending(limit=100)
        if not pending:
            return 0
        now = datetime.now(timezone.utc)
        oldest = datetime.fromisoformat(pending[0].created_at)
        newest = datetime.fromisoformat(pending[-1].created_at)
        if (now - newest).total_seconds() < quiet_seconds and (
            now - oldest
        ).total_seconds() < max_wait_seconds:
            return 0
        return len(pending)

    def counts(self) -> dict[str, int]:
        result = {
            "pending": 0,
            "claimed": 0,
            "done": 0,
            "failed": 0,
            "cancelled": 0,
            "reply_pending": 0,
        }
        with self._connect() as conn:
            for row in conn.execute(
                "SELECT status, COUNT(*) AS n FROM messages GROUP BY status"
            ):
                if row["status"] in result:
                    result[row["status"]] = int(row["n"])
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM messages "
                "WHERE reply_status IN ('pending','sending')"
            ).fetchone()
            result["reply_pending"] = int(row["n"])
        return result

    def recent(self, limit: int = 5) -> list[Message]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM messages ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [Message.from_row(row) for row in rows]

    def cancel_pending(self, discord_message_id: str | None = None) -> Message | None:
        """Cancel one pending message, or the newest pending one by default.

        A claimed message is already being worked on and cannot be cancelled
        through the queue; the worker has to be stopped through Muse.
        """
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if discord_message_id:
                row = conn.execute(
                    "SELECT * FROM messages WHERE discord_message_id=? "
                    "AND status='pending'",
                    (str(discord_message_id),),
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM messages WHERE status='pending' "
                    "ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE messages SET status='cancelled', reply_status='none' "
                "WHERE discord_message_id=? AND status='pending'",
                (row["discord_message_id"],),
            )
            cancelled = conn.execute(
                "SELECT * FROM messages WHERE discord_message_id=?",
                (row["discord_message_id"],),
            ).fetchone()
            return Message.from_row(cancelled)

    def cancel_all_pending(self) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE messages SET status='cancelled', reply_status='none' "
                "WHERE status='pending'"
            )
            return cur.rowcount

    def retry(self, discord_message_id: str) -> Message | None:
        """Requeue failed work, or reset a failed reply send."""
        message = self.get(discord_message_id)
        if message is None:
            return None
        with self._connect() as conn:
            if message.reply_status == "pending" and message.send_attempts > 0:
                conn.execute(
                    "UPDATE messages SET send_attempts=0, error=NULL "
                    "WHERE discord_message_id=?",
                    (str(discord_message_id),),
                )
            elif message.status == "failed":
                conn.execute(
                    "UPDATE messages SET status='pending', claimed_at=NULL, "
                    "reply_text=NULL, reply_files_json='[]', "
                    "reply_status='none', send_attempts=0, error=NULL "
                    "WHERE discord_message_id=?",
                    (str(discord_message_id),),
                )
            else:
                return None
        return self.get(discord_message_id)
