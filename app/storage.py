from __future__ import annotations

import secrets
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from app.config import SettingsConfig


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tag_matches(subscriber_tags: str, target_tag: str) -> bool:
    if not target_tag or not target_tag.strip():
        return True
    wanted = target_tag.strip().lower()
    tags = [t.strip().lower() for t in (subscriber_tags or "").split(",") if t.strip()]
    return wanted in tags


DEFAULT_SETTINGS: dict[str, Any] = {
    "id": 1,
    "provider": "smtp",
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "smtp_security": "tls",
    "smtp_user": "",
    "smtp_password": "",
    "brevo_api_key": "",
    "from_name": "Mi Newsletter",
    "from_email": "",
    "reply_to": "",
    "daily_limit": 80,
    "min_interval_seconds": 300,
    "batch_size": 3,
    "send_window_start": 8,
    "send_window_end": 22,
    "timezone_offset_minutes": -180,
    "public_base_url": "",
}


class BaseStore:
    mode: str = "base"

    def get_settings(self) -> dict[str, Any]:
        raise NotImplementedError

    def update_settings(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def list_subscribers(
        self,
        status: str | None = None,
        search: str | None = None,
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def count_subscribers(self, status: str | None = None) -> int:
        raise NotImplementedError

    def get_subscriber_by_id(self, subscriber_id: int) -> dict[str, Any] | None:
        raise NotImplementedError

    def get_subscriber_by_token(self, token: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def upsert_subscriber(
        self,
        email: str,
        name: str = "",
        tags: str = "",
        status: str = "active",
        phone: str = "",
    ) -> tuple[dict[str, Any], bool]:
        raise NotImplementedError

    def update_subscriber(self, subscriber_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        raise NotImplementedError

    def delete_subscriber(self, subscriber_id: int) -> bool:
        raise NotImplementedError

    def bulk_tag_subscribers(self, tag: str, only_empty: bool = True) -> int:
        raise NotImplementedError

    def unsubscribe_by_token(self, token: str) -> dict[str, Any] | None:
        raise NotImplementedError

    def list_campaigns(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def get_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        raise NotImplementedError

    def get_campaign_stats(self, campaign_id: int) -> dict[str, Any] | None:
        raise NotImplementedError

    def get_active_campaign(self) -> dict[str, Any] | None:
        raise NotImplementedError

    def create_campaign(self, data: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def update_campaign(self, campaign_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        raise NotImplementedError

    def delete_campaign(self, campaign_id: int) -> bool:
        raise NotImplementedError

    def enqueue_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        raise NotImplementedError

    def pause_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        raise NotImplementedError

    def resume_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        raise NotImplementedError

    def cancel_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        raise NotImplementedError

    def get_pending_queue_items(self, campaign_id: int, limit: int) -> list[dict[str, Any]]:
        raise NotImplementedError

    def count_pending_queue_items(self, campaign_id: int) -> int:
        raise NotImplementedError

    def mark_queue_item(
        self,
        queue_id: int,
        status: str,
        error: str = "",
        sent_at: str | None = None,
    ) -> None:
        raise NotImplementedError

    def record_tracking_event(self, queue_id: int, event_type: str) -> None:
        raise NotImplementedError

    def increment_campaign_counts(
        self,
        campaign_id: int,
        sent_delta: int = 0,
        failed_delta: int = 0,
        mark_completed: bool = False,
    ) -> dict[str, Any] | None:
        raise NotImplementedError

    def add_send_log(
        self,
        campaign_id: int | None,
        subscriber_id: int | None,
        email: str,
        status: str,
        error_message: str = "",
        sent_at: str | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def list_send_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        raise NotImplementedError

    def count_sent_since(self, since_iso: str) -> int:
        raise NotImplementedError

    def get_last_sent_at(self) -> str | None:
        raise NotImplementedError

    def upload_image(
        self,
        filename: str,
        content: bytes,
        content_type: str,
        public_base_url: str,
    ) -> str:
        raise NotImplementedError


class SQLiteStore(BaseStore):
    mode = "sqlite"

    def __init__(self, db_path: str, uploads_dir: Path):
        self.db_path = db_path
        self.uploads_dir = uploads_dir
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    id INTEGER PRIMARY KEY DEFAULT 1,
                    provider TEXT NOT NULL DEFAULT 'smtp',
                    smtp_host TEXT NOT NULL DEFAULT 'smtp.gmail.com',
                    smtp_port INTEGER NOT NULL DEFAULT 587,
                    smtp_security TEXT NOT NULL DEFAULT 'tls',
                    smtp_user TEXT NOT NULL DEFAULT '',
                    smtp_password TEXT NOT NULL DEFAULT '',
                    brevo_api_key TEXT NOT NULL DEFAULT '',
                    from_name TEXT NOT NULL DEFAULT 'Mi Newsletter',
                    from_email TEXT NOT NULL DEFAULT '',
                    reply_to TEXT NOT NULL DEFAULT '',
                    daily_limit INTEGER NOT NULL DEFAULT 80,
                    min_interval_seconds INTEGER NOT NULL DEFAULT 300,
                    batch_size INTEGER NOT NULL DEFAULT 3,
                    send_window_start INTEGER NOT NULL DEFAULT 8,
                    send_window_end INTEGER NOT NULL DEFAULT 22,
                    timezone_offset_minutes INTEGER NOT NULL DEFAULT -180,
                    public_base_url TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS subscribers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL DEFAULT '',
                    phone TEXT NOT NULL DEFAULT '',
                    tags TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    unsubscribe_token TEXT NOT NULL UNIQUE,
                    created_at TEXT NOT NULL,
                    unsubscribed_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_subscribers_status ON subscribers(status);

                CREATE TABLE IF NOT EXISTS campaigns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    preheader TEXT NOT NULL DEFAULT '',
                    html_content TEXT NOT NULL DEFAULT '',
                    target_tag TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'draft',
                    daily_limit_override INTEGER,
                    interval_seconds_override INTEGER,
                    batch_size_override INTEGER,
                    total_recipients INTEGER NOT NULL DEFAULT 0,
                    sent_count INTEGER NOT NULL DEFAULT 0,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS campaign_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id INTEGER NOT NULL REFERENCES campaigns(id) ON DELETE CASCADE,
                    subscriber_id INTEGER NOT NULL REFERENCES subscribers(id) ON DELETE CASCADE,
                    email TEXT NOT NULL,
                    name TEXT NOT NULL DEFAULT '',
                    unsubscribe_token TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    sent_at TEXT,
                    open_count INTEGER NOT NULL DEFAULT 0,
                    first_opened_at TEXT,
                    click_count INTEGER NOT NULL DEFAULT 0,
                    first_clicked_at TEXT,
                    created_at TEXT NOT NULL,
                    UNIQUE(campaign_id, subscriber_id)
                );

                CREATE INDEX IF NOT EXISTS idx_queue_campaign_status ON campaign_queue(campaign_id, status);

                CREATE TABLE IF NOT EXISTS send_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    campaign_id INTEGER REFERENCES campaigns(id) ON DELETE SET NULL,
                    subscriber_id INTEGER REFERENCES subscribers(id) ON DELETE SET NULL,
                    email TEXT NOT NULL,
                    status TEXT NOT NULL,
                    error_message TEXT NOT NULL DEFAULT '',
                    sent_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_send_logs_sent_at ON send_logs(sent_at DESC);
                """
            )
            row = conn.execute("SELECT id FROM settings WHERE id = 1").fetchone()
            if not row:
                conn.execute(
                    "INSERT INTO settings (id, updated_at) VALUES (1, ?)",
                    (utc_now_iso(),),
                )
            # Safe migration for existing SQLite databases without phone column
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(subscribers)").fetchall()}
            if "phone" not in cols:
                conn.execute("ALTER TABLE subscribers ADD COLUMN phone TEXT NOT NULL DEFAULT ''")

    def get_settings(self) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
            if not row:
                return dict(DEFAULT_SETTINGS, updated_at=utc_now_iso())
            return dict(row)

    def update_settings(self, data: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "provider",
            "smtp_host",
            "smtp_port",
            "smtp_security",
            "smtp_user",
            "smtp_password",
            "brevo_api_key",
            "from_name",
            "from_email",
            "reply_to",
            "daily_limit",
            "min_interval_seconds",
            "batch_size",
            "send_window_start",
            "send_window_end",
            "timezone_offset_minutes",
            "public_base_url",
        }
        payload = {k: v for k, v in data.items() if k in allowed}
        payload["updated_at"] = utc_now_iso()
        cols = ", ".join(f"{k} = ?" for k in payload)
        vals = list(payload.values())
        with self._connect() as conn:
            conn.execute(f"UPDATE settings SET {cols} WHERE id = 1", vals)
        return self.get_settings()

    def list_subscribers(
        self,
        status: str | None = None,
        search: str | None = None,
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        query = "SELECT * FROM subscribers WHERE 1=1"
        params: list[Any] = []
        if status and status != "all":
            query += " AND status = ?"
            params.append(status)
        if search:
            like = f"%{search.strip()}%"
            query += " AND (email LIKE ? OR name LIKE ? OR tags LIKE ?)"
            params.extend([like, like, like])
        query += " ORDER BY id DESC"
        with self._connect() as conn:
            rows = [dict(r) for r in conn.execute(query, params).fetchall()]
        if tag:
            rows = [r for r in rows if _tag_matches(r.get("tags", ""), tag)]
        return rows

    def count_subscribers(self, status: str | None = None) -> int:
        with self._connect() as conn:
            if status:
                row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM subscribers WHERE status = ?",
                    (status,),
                ).fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) AS cnt FROM subscribers").fetchone()
            return int(row["cnt"]) if row else 0

    def get_subscriber_by_id(self, subscriber_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM subscribers WHERE id = ?",
                (subscriber_id,),
            ).fetchone()
            return dict(row) if row else None

    def get_subscriber_by_token(self, token: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM subscribers WHERE unsubscribe_token = ?",
                (token,),
            ).fetchone()
            return dict(row) if row else None

    def upsert_subscriber(
        self,
        email: str,
        name: str = "",
        tags: str = "",
        status: str = "active",
        phone: str = "",
    ) -> tuple[dict[str, Any], bool]:
        norm_email = email.strip().lower()
        now = utc_now_iso()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT * FROM subscribers WHERE email = ?",
                (norm_email,),
            ).fetchone()
            if existing:
                new_name = name.strip() if name.strip() else existing["name"]
                new_tags = tags.strip() if tags.strip() else existing["tags"]
                new_phone = phone.strip() if phone.strip() else (existing["phone"] if "phone" in existing.keys() else "")
                conn.execute(
                    "UPDATE subscribers SET name = ?, phone = ?, tags = ?, status = ? WHERE id = ?",
                    (new_name, new_phone, new_tags, status or existing["status"], existing["id"]),
                )
                updated = conn.execute(
                    "SELECT * FROM subscribers WHERE id = ?",
                    (existing["id"],),
                ).fetchone()
                return dict(updated), False

            token = secrets.token_urlsafe(24)
            cur = conn.execute(
                """
                INSERT INTO subscribers (email, name, phone, tags, status, unsubscribe_token, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (norm_email, name.strip(), phone.strip(), tags.strip(), status or "active", token, now),
            )
            created = conn.execute(
                "SELECT * FROM subscribers WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
            return dict(created), True

    def update_subscriber(self, subscriber_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"email", "name", "phone", "tags", "status"}
        payload: dict[str, Any] = {}
        for k, v in data.items():
            if k in allowed and v is not None:
                payload[k] = v.strip().lower() if k == "email" else v
        if not payload:
            return self.get_subscriber_by_id(subscriber_id)
        if payload.get("status") == "unsubscribed":
            payload["unsubscribed_at"] = utc_now_iso()
        elif payload.get("status") == "active":
            payload["unsubscribed_at"] = None
        cols = ", ".join(f"{k} = ?" for k in payload)
        vals = list(payload.values()) + [subscriber_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE subscribers SET {cols} WHERE id = ?", vals)
        return self.get_subscriber_by_id(subscriber_id)

    def delete_subscriber(self, subscriber_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM subscribers WHERE id = ?", (subscriber_id,))
            return cur.rowcount > 0

    def bulk_tag_subscribers(self, tag: str, only_empty: bool = True) -> int:
        clean_tag = tag.strip()
        if not clean_tag:
            return 0
        with self._connect() as conn:
            if only_empty:
                cur = conn.execute(
                    "UPDATE subscribers SET tags = ? WHERE TRIM(COALESCE(tags, '')) = ''",
                    (clean_tag,),
                )
            else:
                cur = conn.execute("UPDATE subscribers SET tags = ?", (clean_tag,))
            return cur.rowcount

    def unsubscribe_by_token(self, token: str) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM subscribers WHERE unsubscribe_token = ?",
                (token,),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE subscribers SET status = 'unsubscribed', unsubscribed_at = ? WHERE id = ?",
                (now, row["id"]),
            )
            conn.execute(
                """
                UPDATE campaign_queue
                SET status = 'skipped', last_error = 'Unsubscribed'
                WHERE subscriber_id = ? AND status = 'pending'
                """,
                (row["id"],),
            )
            updated = conn.execute(
                "SELECT * FROM subscribers WHERE id = ?",
                (row["id"],),
            ).fetchone()
            return dict(updated)

    def list_campaigns(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM campaigns ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def get_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (campaign_id,)).fetchone()
            return dict(row) if row else None

    def get_campaign_stats(self, campaign_id: int) -> dict[str, Any] | None:
        campaign = self.get_campaign(campaign_id)
        if not campaign:
            return None
        with self._connect() as conn:
            counts_rows = conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM campaign_queue WHERE campaign_id = ? GROUP BY status",
                (campaign_id,),
            ).fetchall()
            queue_counts = {r["status"]: int(r["cnt"]) for r in counts_rows}
            failed_rows = conn.execute(
                """
                SELECT email, name, attempts, last_error, created_at
                FROM campaign_queue
                WHERE campaign_id = ? AND status = 'failed'
                ORDER BY id DESC
                LIMIT 50
                """,
                (campaign_id,),
            ).fetchall()
            log_rows = conn.execute(
                """
                SELECT email, status, error_message, sent_at
                FROM send_logs
                WHERE campaign_id = ?
                ORDER BY sent_at DESC, id DESC
                LIMIT 50
                """,
                (campaign_id,),
            ).fetchall()
            track_row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN open_count > 0 THEN 1 ELSE 0 END) AS unique_opens,
                    COALESCE(SUM(open_count), 0) AS total_opens,
                    SUM(CASE WHEN click_count > 0 THEN 1 ELSE 0 END) AS unique_clicks,
                    COALESCE(SUM(click_count), 0) AS total_clicks
                FROM campaign_queue
                WHERE campaign_id = ?
                """,
                (campaign_id,),
            ).fetchone()
            all_queue = conn.execute(
                """
                SELECT email, status, open_count, first_opened_at, click_count, first_clicked_at, last_error
                FROM campaign_queue
                WHERE campaign_id = ?
                """,
                (campaign_id,),
            ).fetchall()
        engaged = [
            dict(r)
            for r in sorted(
                all_queue,
                key=lambda x: (int(x["click_count"] or 0), int(x["open_count"] or 0)),
                reverse=True,
            )
            if int(r["open_count"] or 0) > 0 or int(r["click_count"] or 0) > 0
        ][:50]
        return {
            "campaign": campaign,
            "queue_counts": queue_counts,
            "tracking": {
                "unique_opens": int(track_row["unique_opens"] or 0) if track_row else 0,
                "total_opens": int(track_row["total_opens"] or 0) if track_row else 0,
                "unique_clicks": int(track_row["unique_clicks"] or 0) if track_row else 0,
                "total_clicks": int(track_row["total_clicks"] or 0) if track_row else 0,
            },
            "queue_rows": [dict(r) for r in all_queue],
            "engaged_items": engaged,
            "failed_items": [dict(r) for r in failed_rows],
            "recent_logs": [dict(r) for r in log_rows],
        }

    def get_active_campaign(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM campaigns WHERE status = 'running' ORDER BY COALESCE(started_at, created_at) ASC, id ASC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None

    def create_campaign(self, data: dict[str, Any]) -> dict[str, Any]:
        now = utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO campaigns (
                    title, subject, preheader, html_content, target_tag, status,
                    daily_limit_override, interval_seconds_override, batch_size_override,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?)
                """,
                (
                    data.get("title", "Sin título"),
                    data.get("subject", ""),
                    data.get("preheader", ""),
                    data.get("html_content", ""),
                    data.get("target_tag", ""),
                    data.get("daily_limit_override"),
                    data.get("interval_seconds_override"),
                    data.get("batch_size_override"),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM campaigns WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def update_campaign(self, campaign_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {
            "title",
            "subject",
            "preheader",
            "html_content",
            "target_tag",
            "daily_limit_override",
            "interval_seconds_override",
            "batch_size_override",
        }
        payload = {k: v for k, v in data.items() if k in allowed}
        if not payload:
            return self.get_campaign(campaign_id)
        payload["updated_at"] = utc_now_iso()
        cols = ", ".join(f"{k} = ?" for k in payload)
        vals = list(payload.values()) + [campaign_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE campaigns SET {cols} WHERE id = ?", vals)
        return self.get_campaign(campaign_id)

    def delete_campaign(self, campaign_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM campaigns WHERE id = ?", (campaign_id,))
            return cur.rowcount > 0

    def enqueue_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        campaign = self.get_campaign(campaign_id)
        if not campaign:
            return None
        now = utc_now_iso()
        subs = self.list_subscribers(status="active", tag=campaign.get("target_tag") or None)
        with self._connect() as conn:
            for sub in subs:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO campaign_queue (
                        campaign_id, subscriber_id, email, name, unsubscribe_token, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        campaign_id,
                        sub["id"],
                        sub["email"],
                        sub.get("name", ""),
                        sub["unsubscribe_token"],
                        now,
                    ),
                )
            total_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM campaign_queue WHERE campaign_id = ?",
                (campaign_id,),
            ).fetchone()
            total = int(total_row["cnt"]) if total_row else 0
            new_status = "completed" if total == 0 else "running"
            completed_at = now if total == 0 else None
            conn.execute(
                """
                UPDATE campaigns
                SET status = ?, total_recipients = ?, started_at = COALESCE(started_at, ?),
                    completed_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_status, total, now, completed_at, now, campaign_id),
            )
        return self.get_campaign(campaign_id)

    def pause_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE campaigns SET status = 'paused', updated_at = ? WHERE id = ?",
                (utc_now_iso(), campaign_id),
            )
        return self.get_campaign(campaign_id)

    def resume_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE campaigns SET status = 'running', updated_at = ? WHERE id = ?",
                (utc_now_iso(), campaign_id),
            )
        return self.get_campaign(campaign_id)

    def cancel_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                "UPDATE campaign_queue SET status = 'cancelled' WHERE campaign_id = ? AND status = 'pending'",
                (campaign_id,),
            )
            conn.execute(
                "UPDATE campaigns SET status = 'cancelled', completed_at = ?, updated_at = ? WHERE id = ?",
                (now, now, campaign_id),
            )
        return self.get_campaign(campaign_id)

    def get_pending_queue_items(self, campaign_id: int, limit: int) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM campaign_queue
                WHERE campaign_id = ? AND status = 'pending'
                ORDER BY id ASC
                LIMIT ?
                """,
                (campaign_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_pending_queue_items(self, campaign_id: int) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM campaign_queue WHERE campaign_id = ? AND status = 'pending'",
                (campaign_id,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def mark_queue_item(
        self,
        queue_id: int,
        status: str,
        error: str = "",
        sent_at: str | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                UPDATE campaign_queue
                SET status = ?, attempts = attempts + 1, last_error = ?, sent_at = COALESCE(?, sent_at)
                WHERE id = ?
                """,
                (status, error, sent_at, queue_id),
            )

    def record_tracking_event(self, queue_id: int, event_type: str) -> None:
        now = utc_now_iso()
        with self._connect() as conn:
            if event_type == "open":
                conn.execute(
                    """
                    UPDATE campaign_queue
                    SET open_count = open_count + 1,
                        first_opened_at = COALESCE(first_opened_at, ?)
                    WHERE id = ?
                    """,
                    (now, queue_id),
                )
            elif event_type == "click":
                conn.execute(
                    """
                    UPDATE campaign_queue
                    SET click_count = click_count + 1,
                        first_clicked_at = COALESCE(first_clicked_at, ?)
                    WHERE id = ?
                    """,
                    (now, queue_id),
                )

    def increment_campaign_counts(
        self,
        campaign_id: int,
        sent_delta: int = 0,
        failed_delta: int = 0,
        mark_completed: bool = False,
    ) -> dict[str, Any] | None:
        now = utc_now_iso()
        with self._connect() as conn:
            if mark_completed:
                conn.execute(
                    """
                    UPDATE campaigns
                    SET sent_count = sent_count + ?, failed_count = failed_count + ?,
                        status = 'completed', completed_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (sent_delta, failed_delta, now, now, campaign_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE campaigns
                    SET sent_count = sent_count + ?, failed_count = failed_count + ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (sent_delta, failed_delta, now, campaign_id),
                )
        return self.get_campaign(campaign_id)

    def add_send_log(
        self,
        campaign_id: int | None,
        subscriber_id: int | None,
        email: str,
        status: str,
        error_message: str = "",
        sent_at: str | None = None,
    ) -> dict[str, Any]:
        ts = sent_at or utc_now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO send_logs (campaign_id, subscriber_id, email, status, error_message, sent_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (campaign_id, subscriber_id, email, status, error_message, ts),
            )
            row = conn.execute("SELECT * FROM send_logs WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def list_send_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM send_logs ORDER BY sent_at DESC, id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def count_sent_since(self, since_iso: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM send_logs WHERE status = 'sent' AND sent_at >= ?",
                (since_iso,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def get_last_sent_at(self) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT sent_at FROM send_logs WHERE status = 'sent' ORDER BY sent_at DESC, id DESC LIMIT 1"
            ).fetchone()
            return row["sent_at"] if row else None

    def upload_image(
        self,
        filename: str,
        content: bytes,
        content_type: str,
        public_base_url: str,
    ) -> str:
        ext = Path(filename).suffix.lower() or ".png"
        safe_name = f"{uuid.uuid4().hex}{ext}"
        dest = self.uploads_dir / safe_name
        dest.write_bytes(content)
        base = public_base_url.rstrip("/")
        if base:
            return f"{base}/uploads/{safe_name}"
        return f"/uploads/{safe_name}"


class SupabaseStore(BaseStore):
    mode = "supabase"

    def __init__(self, url: str, service_key: str, bucket: str):
        self.url = url.rstrip("/")
        self.service_key = service_key
        self.bucket = bucket
        self.rest_url = f"{self.url}/rest/v1"
        self.storage_url = f"{self.url}/storage/v1"

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = {
            "apikey": self.service_key,
            "Content-Type": "application/json",
            "Prefer": "return=representation",
        }
        if not self.service_key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {self.service_key}"
        if extra:
            headers.update(extra)
        return headers

    def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | list[tuple[str, str]] | None = None,
        json_data: Any = None,
        extra_headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        with httpx.Client(timeout=20.0) as client:
            resp = client.request(
                method,
                f"{self.rest_url}/{path.lstrip('/')}",
                params=params,
                json=json_data,
                headers=self._headers(extra_headers),
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"Supabase ({resp.status_code}): {resp.text[:300]}")
            return resp

    def get_settings(self) -> dict[str, Any]:
        resp = self._request("GET", "settings", params={"id": "eq.1", "select": "*"})
        rows = resp.json()
        if rows:
            return rows[0]
        created = self._request("POST", "settings", json_data={"id": 1}).json()
        return created[0] if created else dict(DEFAULT_SETTINGS)

    def update_settings(self, data: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "provider",
            "smtp_host",
            "smtp_port",
            "smtp_security",
            "smtp_user",
            "smtp_password",
            "brevo_api_key",
            "from_name",
            "from_email",
            "reply_to",
            "daily_limit",
            "min_interval_seconds",
            "batch_size",
            "send_window_start",
            "send_window_end",
            "timezone_offset_minutes",
            "public_base_url",
        }
        payload = {k: v for k, v in data.items() if k in allowed}
        payload["updated_at"] = utc_now_iso()
        resp = self._request("PATCH", "settings", params={"id": "eq.1"}, json_data=payload)
        rows = resp.json()
        return rows[0] if rows else self.get_settings()

    def list_subscribers(
        self,
        status: str | None = None,
        search: str | None = None,
        tag: str | None = None,
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        offset = 0
        page_size = 1000
        while True:
            params: list[tuple[str, str]] = [
                ("select", "*"),
                ("order", "id.desc"),
                ("limit", str(page_size)),
                ("offset", str(offset)),
            ]
            if status and status != "all":
                params.append(("status", f"eq.{status}"))
            if search:
                q = search.strip()
                params.append(("or", f"(email.ilike.*{q}*,name.ilike.*{q}*,tags.ilike.*{q}*)"))
            batch = self._request("GET", "subscribers", params=params).json()
            rows.extend(batch)
            if len(batch) < page_size:
                break
            offset += page_size
        if tag:
            rows = [r for r in rows if _tag_matches(r.get("tags", ""), tag)]
        return rows

    def count_subscribers(self, status: str | None = None) -> int:
        params: dict[str, str] = {"select": "id"}
        if status:
            params["status"] = f"eq.{status}"
        resp = self._request(
            "GET",
            "subscribers",
            params=params,
            extra_headers={"Prefer": "count=exact", "Range": "0-0"},
        )
        content_range = resp.headers.get("Content-Range", "")
        if "/" in content_range:
            total = content_range.split("/")[-1]
            if total.isdigit():
                return int(total)
        return len(resp.json())

    def get_subscriber_by_id(self, subscriber_id: int) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "subscribers",
            params={"id": f"eq.{subscriber_id}", "select": "*"},
        ).json()
        return rows[0] if rows else None

    def get_subscriber_by_token(self, token: str) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "subscribers",
            params={"unsubscribe_token": f"eq.{token}", "select": "*"},
        ).json()
        return rows[0] if rows else None

    def upsert_subscriber(
        self,
        email: str,
        name: str = "",
        tags: str = "",
        status: str = "active",
        phone: str = "",
    ) -> tuple[dict[str, Any], bool]:
        norm_email = email.strip().lower()
        existing = self._request(
            "GET",
            "subscribers",
            params={"email": f"eq.{norm_email}", "select": "*"},
        ).json()
        if existing:
            cur = existing[0]
            payload = {
                "name": name.strip() if name.strip() else cur.get("name", ""),
                "tags": tags.strip() if tags.strip() else cur.get("tags", ""),
                "status": status or cur.get("status", "active"),
            }
            if phone.strip():
                payload["phone"] = phone.strip()
            try:
                updated = self._request(
                    "PATCH",
                    "subscribers",
                    params={"id": f"eq.{cur['id']}"},
                    json_data=payload,
                ).json()
            except RuntimeError:
                payload.pop("phone", None)
                updated = self._request(
                    "PATCH",
                    "subscribers",
                    params={"id": f"eq.{cur['id']}"},
                    json_data=payload,
                ).json()
            return updated[0], False

        new_payload = {
            "email": norm_email,
            "name": name.strip(),
            "tags": tags.strip(),
            "status": status or "active",
            "unsubscribe_token": secrets.token_urlsafe(24),
        }
        if phone.strip():
            new_payload["phone"] = phone.strip()
        try:
            created = self._request("POST", "subscribers", json_data=new_payload).json()
        except RuntimeError:
            new_payload.pop("phone", None)
            created = self._request("POST", "subscribers", json_data=new_payload).json()
        return created[0], True

    def update_subscriber(self, subscriber_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"email", "name", "phone", "tags", "status"}
        payload: dict[str, Any] = {}
        for k, v in data.items():
            if k in allowed and v is not None:
                payload[k] = v.strip().lower() if k == "email" else v
        if not payload:
            return self.get_subscriber_by_id(subscriber_id)
        if payload.get("status") == "unsubscribed":
            payload["unsubscribed_at"] = utc_now_iso()
        elif payload.get("status") == "active":
            payload["unsubscribed_at"] = None
        rows = self._request(
            "PATCH",
            "subscribers",
            params={"id": f"eq.{subscriber_id}"},
            json_data=payload,
        ).json()
        return rows[0] if rows else None

    def delete_subscriber(self, subscriber_id: int) -> bool:
        rows = self._request(
            "DELETE",
            "subscribers",
            params={"id": f"eq.{subscriber_id}"},
        ).json()
        return len(rows) > 0

    def bulk_tag_subscribers(self, tag: str, only_empty: bool = True) -> int:
        clean_tag = tag.strip()
        if not clean_tag:
            return 0
        params: dict[str, str] = {"tags": "eq."} if only_empty else {"id": "gt.0"}
        rows = self._request(
            "PATCH",
            "subscribers",
            params=params,
            json_data={"tags": clean_tag},
        ).json()
        return len(rows)

    def unsubscribe_by_token(self, token: str) -> dict[str, Any] | None:
        sub = self.get_subscriber_by_token(token)
        if not sub:
            return None
        updated = self._request(
            "PATCH",
            "subscribers",
            params={"id": f"eq.{sub['id']}"},
            json_data={"status": "unsubscribed", "unsubscribed_at": utc_now_iso()},
        ).json()
        self._request(
            "PATCH",
            "campaign_queue",
            params={"subscriber_id": f"eq.{sub['id']}", "status": "eq.pending"},
            json_data={"status": "skipped", "last_error": "Unsubscribed"},
        )
        return updated[0] if updated else sub

    def list_campaigns(self) -> list[dict[str, Any]]:
        return self._request(
            "GET",
            "campaigns",
            params={"select": "*", "order": "id.desc"},
        ).json()

    def get_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "campaigns",
            params={"id": f"eq.{campaign_id}", "select": "*"},
        ).json()
        return rows[0] if rows else None

    def get_campaign_stats(self, campaign_id: int) -> dict[str, Any] | None:
        campaign = self.get_campaign(campaign_id)
        if not campaign:
            return None
        queue_counts: dict[str, int] = {}
        for st in ("pending", "sent", "failed", "skipped", "cancelled"):
            resp = self._request(
                "GET",
                "campaign_queue",
                params={"campaign_id": f"eq.{campaign_id}", "status": f"eq.{st}", "select": "id"},
                extra_headers={"Prefer": "count=exact", "Range": "0-0"},
            )
            cr = resp.headers.get("Content-Range", "")
            cnt = int(cr.split("/")[-1]) if "/" in cr and cr.split("/")[-1].isdigit() else len(resp.json())
            if cnt > 0:
                queue_counts[st] = cnt

        failed_items = self._request(
            "GET",
            "campaign_queue",
            params={
                "campaign_id": f"eq.{campaign_id}",
                "status": "eq.failed",
                "select": "email,name,attempts,last_error,created_at",
                "order": "id.desc",
                "limit": "50",
            },
        ).json()
        recent_logs = self._request(
            "GET",
            "send_logs",
            params={
                "campaign_id": f"eq.{campaign_id}",
                "select": "email,status,error_message,sent_at",
                "order": "sent_at.desc,id.desc",
                "limit": "50",
            },
        ).json()
        tracking = {"unique_opens": 0, "total_opens": 0, "unique_clicks": 0, "total_clicks": 0}
        queue_rows: list[dict[str, Any]] = []
        engaged_items: list[dict[str, Any]] = []
        try:
            queue_rows = self._request(
                "GET",
                "campaign_queue",
                params={
                    "campaign_id": f"eq.{campaign_id}",
                    "select": "email,status,open_count,first_opened_at,click_count,first_clicked_at,last_error",
                    "limit": "1000",
                },
            ).json()
            for r in queue_rows:
                oc = int(r.get("open_count") or 0)
                cc = int(r.get("click_count") or 0)
                if oc > 0:
                    tracking["unique_opens"] += 1
                    tracking["total_opens"] += oc
                if cc > 0:
                    tracking["unique_clicks"] += 1
                    tracking["total_clicks"] += cc
            engaged_items = sorted(
                [r for r in queue_rows if (r.get("open_count") or 0) > 0 or (r.get("click_count") or 0) > 0],
                key=lambda x: (int(x.get("click_count") or 0), int(x.get("open_count") or 0)),
                reverse=True,
            )[:50]
        except Exception:
            pass
        return {
            "campaign": campaign,
            "queue_counts": queue_counts,
            "tracking": tracking,
            "queue_rows": queue_rows,
            "engaged_items": engaged_items,
            "failed_items": failed_items,
            "recent_logs": recent_logs,
        }

    def get_active_campaign(self) -> dict[str, Any] | None:
        rows = self._request(
            "GET",
            "campaigns",
            params={"status": "eq.running", "select": "*", "order": "id.asc", "limit": "1"},
        ).json()
        return rows[0] if rows else None

    def create_campaign(self, data: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "title": data.get("title", "Sin título"),
            "subject": data.get("subject", ""),
            "preheader": data.get("preheader", ""),
            "html_content": data.get("html_content", ""),
            "target_tag": data.get("target_tag", ""),
            "status": "draft",
            "daily_limit_override": data.get("daily_limit_override"),
            "interval_seconds_override": data.get("interval_seconds_override"),
            "batch_size_override": data.get("batch_size_override"),
        }
        rows = self._request("POST", "campaigns", json_data=payload).json()
        return rows[0]

    def update_campaign(self, campaign_id: int, data: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {
            "title",
            "subject",
            "preheader",
            "html_content",
            "target_tag",
            "daily_limit_override",
            "interval_seconds_override",
            "batch_size_override",
        }
        payload = {k: v for k, v in data.items() if k in allowed}
        if not payload:
            return self.get_campaign(campaign_id)
        payload["updated_at"] = utc_now_iso()
        rows = self._request(
            "PATCH",
            "campaigns",
            params={"id": f"eq.{campaign_id}"},
            json_data=payload,
        ).json()
        return rows[0] if rows else None

    def delete_campaign(self, campaign_id: int) -> bool:
        rows = self._request(
            "DELETE",
            "campaigns",
            params={"id": f"eq.{campaign_id}"},
        ).json()
        return len(rows) > 0

    def enqueue_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        campaign = self.get_campaign(campaign_id)
        if not campaign:
            return None
        now = utc_now_iso()
        subs = self.list_subscribers(status="active", tag=campaign.get("target_tag") or None)
        if subs:
            queue_rows = [
                {
                    "campaign_id": campaign_id,
                    "subscriber_id": s["id"],
                    "email": s["email"],
                    "name": s.get("name", ""),
                    "unsubscribe_token": s["unsubscribe_token"],
                    "status": "pending",
                }
                for s in subs
            ]
            self._request(
                "POST",
                "campaign_queue",
                params={"on_conflict": "campaign_id,subscriber_id"},
                json_data=queue_rows,
                extra_headers={"Prefer": "resolution=ignore-duplicates,return=representation"},
            )
        total_resp = self._request(
            "GET",
            "campaign_queue",
            params={"campaign_id": f"eq.{campaign_id}", "select": "id"},
            extra_headers={"Prefer": "count=exact", "Range": "0-0"},
        )
        total = int(total_resp.headers.get("Content-Range", "0/0").split("/")[-1] or 0)
        new_status = "completed" if total == 0 else "running"
        patch = {
            "status": new_status,
            "total_recipients": total,
            "started_at": campaign.get("started_at") or now,
            "completed_at": now if total == 0 else None,
            "updated_at": now,
        }
        rows = self._request(
            "PATCH",
            "campaigns",
            params={"id": f"eq.{campaign_id}"},
            json_data=patch,
        ).json()
        return rows[0] if rows else None

    def pause_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        rows = self._request(
            "PATCH",
            "campaigns",
            params={"id": f"eq.{campaign_id}"},
            json_data={"status": "paused", "updated_at": utc_now_iso()},
        ).json()
        return rows[0] if rows else None

    def resume_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        rows = self._request(
            "PATCH",
            "campaigns",
            params={"id": f"eq.{campaign_id}"},
            json_data={"status": "running", "updated_at": utc_now_iso()},
        ).json()
        return rows[0] if rows else None

    def cancel_campaign(self, campaign_id: int) -> dict[str, Any] | None:
        now = utc_now_iso()
        self._request(
            "PATCH",
            "campaign_queue",
            params={"campaign_id": f"eq.{campaign_id}", "status": "eq.pending"},
            json_data={"status": "cancelled"},
        )
        rows = self._request(
            "PATCH",
            "campaigns",
            params={"id": f"eq.{campaign_id}"},
            json_data={"status": "cancelled", "completed_at": now, "updated_at": now},
        ).json()
        return rows[0] if rows else None

    def get_pending_queue_items(self, campaign_id: int, limit: int) -> list[dict[str, Any]]:
        return self._request(
            "GET",
            "campaign_queue",
            params={
                "campaign_id": f"eq.{campaign_id}",
                "status": "eq.pending",
                "select": "*",
                "order": "id.asc",
                "limit": str(limit),
            },
        ).json()

    def count_pending_queue_items(self, campaign_id: int) -> int:
        resp = self._request(
            "GET",
            "campaign_queue",
            params={
                "campaign_id": f"eq.{campaign_id}",
                "status": "eq.pending",
                "select": "id",
            },
            extra_headers={"Prefer": "count=exact", "Range": "0-0"},
        )
        content_range = resp.headers.get("Content-Range", "")
        if "/" in content_range:
            total = content_range.split("/")[-1]
            if total.isdigit():
                return int(total)
        return len(resp.json())

    def mark_queue_item(
        self,
        queue_id: int,
        status: str,
        error: str = "",
        sent_at: str | None = None,
    ) -> None:
        rows = self._request(
            "GET",
            "campaign_queue",
            params={"id": f"eq.{queue_id}", "select": "attempts"},
        ).json()
        attempts = (rows[0]["attempts"] if rows else 0) + 1
        payload: dict[str, Any] = {
            "status": status,
            "attempts": attempts,
            "last_error": error,
        }
        if sent_at:
            payload["sent_at"] = sent_at
        self._request(
            "PATCH",
            "campaign_queue",
            params={"id": f"eq.{queue_id}"},
            json_data=payload,
        )

    def record_tracking_event(self, queue_id: int, event_type: str) -> None:
        now = utc_now_iso()
        try:
            rows = self._request(
                "GET",
                "campaign_queue",
                params={
                    "id": f"eq.{queue_id}",
                    "select": "open_count,first_opened_at,click_count,first_clicked_at",
                },
            ).json()
            if not rows:
                return
            row = rows[0]
            if event_type == "open":
                payload = {
                    "open_count": int(row.get("open_count") or 0) + 1,
                    "first_opened_at": row.get("first_opened_at") or now,
                }
            elif event_type == "click":
                payload = {
                    "click_count": int(row.get("click_count") or 0) + 1,
                    "first_clicked_at": row.get("first_clicked_at") or now,
                }
            else:
                return
            self._request(
                "PATCH",
                "campaign_queue",
                params={"id": f"eq.{queue_id}"},
                json_data=payload,
            )
        except Exception:
            pass

    def increment_campaign_counts(
        self,
        campaign_id: int,
        sent_delta: int = 0,
        failed_delta: int = 0,
        mark_completed: bool = False,
    ) -> dict[str, Any] | None:
        campaign = self.get_campaign(campaign_id)
        if not campaign:
            return None
        now = utc_now_iso()
        payload: dict[str, Any] = {
            "sent_count": int(campaign.get("sent_count", 0)) + sent_delta,
            "failed_count": int(campaign.get("failed_count", 0)) + failed_delta,
            "updated_at": now,
        }
        if mark_completed:
            payload["status"] = "completed"
            payload["completed_at"] = now
        rows = self._request(
            "PATCH",
            "campaigns",
            params={"id": f"eq.{campaign_id}"},
            json_data=payload,
        ).json()
        return rows[0] if rows else None

    def add_send_log(
        self,
        campaign_id: int | None,
        subscriber_id: int | None,
        email: str,
        status: str,
        error_message: str = "",
        sent_at: str | None = None,
    ) -> dict[str, Any]:
        payload = {
            "campaign_id": campaign_id,
            "subscriber_id": subscriber_id,
            "email": email,
            "status": status,
            "error_message": error_message,
            "sent_at": sent_at or utc_now_iso(),
        }
        rows = self._request("POST", "send_logs", json_data=payload).json()
        return rows[0]

    def list_send_logs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._request(
            "GET",
            "send_logs",
            params={"select": "*", "order": "sent_at.desc,id.desc", "limit": str(limit)},
        ).json()

    def count_sent_since(self, since_iso: str) -> int:
        resp = self._request(
            "GET",
            "send_logs",
            params={"status": "eq.sent", "sent_at": f"gte.{since_iso}", "select": "id"},
            extra_headers={"Prefer": "count=exact", "Range": "0-0"},
        )
        content_range = resp.headers.get("Content-Range", "")
        if "/" in content_range:
            total = content_range.split("/")[-1]
            if total.isdigit():
                return int(total)
        return len(resp.json())

    def get_last_sent_at(self) -> str | None:
        rows = self._request(
            "GET",
            "send_logs",
            params={"status": "eq.sent", "select": "sent_at", "order": "sent_at.desc", "limit": "1"},
        ).json()
        return rows[0]["sent_at"] if rows else None

    def upload_image(
        self,
        filename: str,
        content: bytes,
        content_type: str,
        public_base_url: str,
    ) -> str:
        ext = Path(filename).suffix.lower() or ".png"
        safe_name = f"{uuid.uuid4().hex}{ext}"
        upload_url = f"{self.storage_url}/object/{self.bucket}/{safe_name}"
        headers = {
            "apikey": self.service_key,
            "Content-Type": content_type or "application/octet-stream",
            "x-upsert": "true",
        }
        if not self.service_key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {self.service_key}"
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(upload_url, content=content, headers=headers)
            if resp.status_code >= 400:
                raise RuntimeError(f"Supabase Storage ({resp.status_code}): {resp.text[:300]}")
        return f"{self.url}/storage/v1/object/public/{self.bucket}/{safe_name}"


def create_store(config: SettingsConfig) -> BaseStore:
    if config.storage_mode == "supabase":
        if not config.supabase_url or not config.supabase_service_key:
            raise RuntimeError("STORAGE_MODE=supabase requiere SUPABASE_URL y SUPABASE_SERVICE_KEY")
        return SupabaseStore(
            url=config.supabase_url,
            service_key=config.supabase_service_key,
            bucket=config.supabase_bucket,
        )
    return SQLiteStore(db_path=config.sqlite_path, uploads_dir=config.uploads_dir)
