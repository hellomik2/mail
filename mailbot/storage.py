from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from .model import ClassificationResult, MailMessage
from .privacy import mask_text


def connect(path: str | Path) -> sqlite3.Connection:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def _messages_table_sql(connection: sqlite3.Connection) -> str | None:
    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'messages'"
    ).fetchone()
    return row["sql"] if row is not None else None


def _is_composite_messages(sql: str) -> bool:
    normalized = " ".join(sql.lower().split())
    return "primary key (account, message_id)" in normalized


def _migrate_messages_table(connection: sqlite3.Connection) -> None:
    sql = _messages_table_sql(connection)
    if sql is None or _is_composite_messages(sql):
        return

    connection.execute("BEGIN IMMEDIATE")
    try:
        connection.execute("DROP TABLE IF EXISTS messages_new")
        connection.execute(
            """
            CREATE TABLE messages_new (
                account TEXT NOT NULL,
                message_id TEXT NOT NULL,
                sender TEXT NOT NULL,
                subject TEXT NOT NULL,
                received_at TEXT NOT NULL,
                category TEXT NOT NULL,
                subtype TEXT NOT NULL DEFAULT '',
                reason TEXT NOT NULL,
                confidence REAL NOT NULL,
                high_risk_reasons TEXT NOT NULL DEFAULT '[]',
                draft_eligible INTEGER NOT NULL,
                draft_block_reasons TEXT NOT NULL DEFAULT '[]',
                attachment_flag TEXT NOT NULL DEFAULT '',
                visibility TEXT NOT NULL,
                retryable INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL,
                processed_at TEXT NOT NULL,
                PRIMARY KEY (account, message_id)
            )
            """
        )
        connection.execute(
            """
            INSERT INTO messages_new (
                account, message_id, sender, subject, received_at, category, subtype,
                reason, confidence, high_risk_reasons, draft_eligible,
                draft_block_reasons, attachment_flag, visibility, retryable, status, processed_at
            )
            SELECT
                account, message_id, sender, subject, received_at, category, subtype,
                reason, confidence, high_risk_reasons, draft_eligible,
                draft_block_reasons, attachment_flag, visibility, retryable, status, processed_at
            FROM messages
            """
        )
        connection.execute("DROP TABLE messages")
        connection.execute("ALTER TABLE messages_new RENAME TO messages")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_account_received ON messages (account, received_at)"
        )
        connection.commit()
    except Exception:
        connection.execute("DROP TABLE IF EXISTS messages_new")
        connection.rollback()
        raise


def init_db(connection: sqlite3.Connection) -> None:
    _migrate_messages_table(connection)
    init_telegram_tables(connection)
    init_seen_provider_ids(connection)
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS messages (
            account TEXT NOT NULL,
            message_id TEXT NOT NULL,
            sender TEXT NOT NULL,
            subject TEXT NOT NULL,
            received_at TEXT NOT NULL,
            category TEXT NOT NULL,
            subtype TEXT NOT NULL DEFAULT '',
            reason TEXT NOT NULL,
            confidence REAL NOT NULL,
            high_risk_reasons TEXT NOT NULL DEFAULT '[]',
            draft_eligible INTEGER NOT NULL,
            draft_block_reasons TEXT NOT NULL DEFAULT '[]',
            attachment_flag TEXT NOT NULL DEFAULT '',
            visibility TEXT NOT NULL,
            retryable INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            processed_at TEXT NOT NULL,
            PRIMARY KEY (account, message_id)
        );

        CREATE INDEX IF NOT EXISTS idx_messages_account_received
            ON messages (account, received_at);

        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            account TEXT NOT NULL,
            message_id TEXT NOT NULL,
            event TEXT NOT NULL,
            category TEXT,
            subtype TEXT,
            draft_eligible INTEGER,
            error_type TEXT,
            detail TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log (ts);

        CREATE TABLE IF NOT EXISTS run_state (
            account TEXT PRIMARY KEY,
            last_success_at TEXT,
            last_status TEXT
        );

        CREATE TABLE IF NOT EXISTS message_bodies (
            account TEXT NOT NULL,
            message_id TEXT NOT NULL,
            ciphertext BLOB,
            algorithm TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            PRIMARY KEY (account, message_id)
        );

        CREATE INDEX IF NOT EXISTS idx_message_bodies_expires
            ON message_bodies (expires_at);

        CREATE TABLE IF NOT EXISTS run_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL,
            duration_ms INTEGER NOT NULL,
            mode TEXT NOT NULL DEFAULT 'normal',
            processed_count INTEGER NOT NULL DEFAULT 0,
            duplicate_count INTEGER NOT NULL DEFAULT 0,
            failure_count INTEGER NOT NULL DEFAULT 0,
            account_status TEXT NOT NULL DEFAULT '{}'
        );

        CREATE INDEX IF NOT EXISTS idx_run_metrics_started
            ON run_metrics (started_at);

        CREATE TABLE IF NOT EXISTS human_time_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            log_date TEXT NOT NULL,
            phase TEXT NOT NULL DEFAULT 'evaluation',
            minutes REAL NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_human_time_date
            ON human_time_logs (log_date);
        """
    )
    connection.commit()


def is_done(connection: sqlite3.Connection, account: str, message_id: str) -> bool:
    row = connection.execute(
        "SELECT status, retryable FROM messages WHERE account = ? AND message_id = ?",
        (account, message_id),
    ).fetchone()
    if row is None:
        return False
    if row["status"] == "processed":
        return True
    return row["status"] == "failed" and int(row["retryable"]) == 0


def _json(value: tuple[str, ...] | list[str]) -> str:
    return json.dumps(list(value), ensure_ascii=False)


def record_message(
    connection: sqlite3.Connection,
    message: MailMessage,
    result: ClassificationResult,
    processed_at: str,
) -> None:
    subject = mask_text(message.subject)
    connection.execute(
        """
        INSERT INTO messages (
            message_id, account, sender, subject, received_at, category, subtype,
            reason, confidence, high_risk_reasons, draft_eligible, draft_block_reasons,
            attachment_flag, visibility, retryable, status, processed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 'processed', ?)
        ON CONFLICT(account, message_id) DO UPDATE SET
            account = excluded.account,
            sender = excluded.sender,
            subject = excluded.subject,
            received_at = excluded.received_at,
            category = excluded.category,
            subtype = excluded.subtype,
            reason = excluded.reason,
            confidence = excluded.confidence,
            high_risk_reasons = excluded.high_risk_reasons,
            draft_eligible = excluded.draft_eligible,
            draft_block_reasons = excluded.draft_block_reasons,
            attachment_flag = excluded.attachment_flag,
            visibility = excluded.visibility,
            retryable = 0,
            status = 'processed',
            processed_at = excluded.processed_at
        """,
        (
            message.message_id,
            message.account,
            message.sender,
            subject,
            message.received_at.isoformat() if message.received_at else processed_at,
            result.category,
            result.subtype,
            result.reason,
            result.confidence,
            _json(result.high_risk_reasons),
            1 if result.draft_eligible else 0,
            _json(result.draft_block_reasons),
            result.attachment_flag,
            result.visibility,
            processed_at,
        ),
    )
    connection.commit()


def mark_failure(
    connection: sqlite3.Connection,
    message: MailMessage,
    error_type: str,
    detail: str,
    processed_at: str,
    retryable: bool,
) -> None:
    subject = mask_text(message.subject)
    connection.execute(
        """
        INSERT INTO messages (
            message_id, account, sender, subject, received_at, category, subtype,
            reason, confidence, high_risk_reasons, draft_eligible, draft_block_reasons,
            attachment_flag, visibility, retryable, status, processed_at
        ) VALUES (?, ?, ?, ?, ?, '보류', '', '처리 실패', 0, '[]', 0, '[]', '', 'notify', ?, 'failed', ?)
        ON CONFLICT(account, message_id) DO UPDATE SET
            category = '보류',
            subtype = '',
            reason = '처리 실패',
            confidence = 0,
            high_risk_reasons = '[]',
            draft_eligible = 0,
            draft_block_reasons = '[]',
            attachment_flag = '',
            visibility = 'notify',
            retryable = excluded.retryable,
            status = 'failed',
            processed_at = excluded.processed_at
        """,
        (
            message.message_id,
            message.account,
            message.sender,
            subject,
            message.received_at.isoformat() if message.received_at else processed_at,
            1 if retryable else 0,
            processed_at,
        ),
    )
    connection.commit()


def audit(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    event: str,
    category: Optional[str] = None,
    subtype: Optional[str] = None,
    draft_eligible: Optional[bool] = None,
    error_type: Optional[str] = None,
    detail: str = "",
) -> None:
    connection.execute(
        """
        INSERT INTO audit_log (
            ts, account, message_id, event, category, subtype, draft_eligible,
            error_type, detail
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
            account,
            message_id,
            event,
            category,
            subtype,
            1 if draft_eligible else (0 if draft_eligible is not None else None),
            error_type,
            mask_text(detail)[:1000],
        ),
    )
    connection.commit()


def set_run_state(
    connection: sqlite3.Connection, account: str, status: str, success: bool
) -> None:
    connection.execute(
        """
        INSERT INTO run_state (account, last_success_at, last_status) VALUES (?, ?, ?)
        ON CONFLICT(account) DO UPDATE SET
            last_success_at = COALESCE(excluded.last_success_at, run_state.last_success_at),
            last_status = excluded.last_status
        """,
        (
            account,
            datetime.now(timezone.utc).isoformat(timespec="seconds") if success else None,
            status,
        ),
    )
    connection.commit()


def cleanup_audit(connection: sqlite3.Connection, retention_days: int) -> int:
    if retention_days <= 0:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).isoformat(timespec="seconds")
    cursor = connection.execute("DELETE FROM audit_log WHERE ts < ?", (cutoff,))
    connection.commit()
    return cursor.rowcount


def _utc_now(now: datetime | None) -> datetime:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _parse_expires(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def store_body(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    plaintext: str,
    retention_days: int,
    crypto=None,
    now: datetime | None = None,
) -> str:
    from .body_crypto import DPAPICrypto

    if retention_days <= 0:
        raise ValueError("retention_days must be positive")
    crypto = crypto or DPAPICrypto()
    created = _utc_now(now)
    expires = created + timedelta(days=int(retention_days))
    ciphertext = crypto.protect(plaintext.encode("utf-8"))
    connection.execute(
        """
        INSERT INTO message_bodies (
            account, message_id, ciphertext, algorithm, created_at, expires_at, status
        ) VALUES (?, ?, ?, ?, ?, ?, 'active')
        ON CONFLICT(account, message_id) DO UPDATE SET
            ciphertext = excluded.ciphertext,
            algorithm = excluded.algorithm,
            created_at = excluded.created_at,
            expires_at = excluded.expires_at,
            status = 'active'
        """,
        (
            account,
            message_id,
            ciphertext,
            "dpapi/current-user",
            created.isoformat(),
            expires.isoformat(),
        ),
    )
    connection.commit()
    return expires.isoformat()


def _body_row(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
) -> sqlite3.Row | None:
    return connection.execute(
        """
        SELECT ciphertext, expires_at, status
        FROM message_bodies
        WHERE account = ? AND message_id = ?
        """,
        (account, message_id),
    ).fetchone()


def get_body(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    crypto=None,
    now: datetime | None = None,
) -> str | None:
    from .body_crypto import DPAPICrypto

    crypto = crypto or DPAPICrypto()
    current = _utc_now(now)
    row = _body_row(connection, account, message_id)
    if row is None or row["status"] != "active" or row["ciphertext"] is None:
        return None
    if _parse_expires(row["expires_at"]) <= current:
        connection.execute(
            """
            UPDATE message_bodies
            SET ciphertext = CAST(NULL AS BLOB), status = 'expired'
            WHERE account = ? AND message_id = ?
            """,
            (account, message_id),
        )
        connection.commit()
        return None
    return crypto.unprotect(bytes(row["ciphertext"])).decode("utf-8")


def body_status(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    now: datetime | None = None,
    crypto=None,
) -> str:
    current = _utc_now(now)
    row = _body_row(connection, account, message_id)
    if row is None:
        return "missing"
    if row["status"] != "active" or row["ciphertext"] is None:
        return "expired"
    if _parse_expires(row["expires_at"]) <= current:
        return "expired"
    return "ready"


def purge_expired_bodies(
    connection: sqlite3.Connection,
    now: datetime | None = None,
) -> int:
    current = _utc_now(now)
    cursor = connection.execute(
        """
        UPDATE message_bodies
        SET ciphertext = CAST(NULL AS BLOB), status = 'expired'
        WHERE status = 'active' AND expires_at <= ?
        """,
        (current.isoformat(),),
    )
    connection.commit()
    return cursor.rowcount


def record_run_metric(
    connection: sqlite3.Connection,
    started_at: str,
    finished_at: str,
    duration_ms: int,
    mode: str,
    processed_count: int,
    duplicate_count: int,
    failure_count: int,
    account_status: dict[str, str],
) -> None:
    connection.execute(
        """
        INSERT INTO run_metrics (
            started_at, finished_at, duration_ms, mode,
            processed_count, duplicate_count, failure_count, account_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            started_at,
            finished_at,
            max(0, int(duration_ms)),
            mode,
            int(processed_count),
            int(duplicate_count),
            int(failure_count),
            json.dumps(account_status, ensure_ascii=False),
        ),
    )
    connection.commit()


def record_human_time(
    connection: sqlite3.Connection,
    log_date: str,
    minutes: float,
    phase: str = "evaluation",
    note: str = "",
) -> None:
    if phase not in ("baseline", "evaluation"):
        raise ValueError("phase must be 'baseline' or 'evaluation'")
    if minutes < 0:
        raise ValueError("minutes must be non-negative")
    connection.execute(
        """
        INSERT INTO human_time_logs (log_date, phase, minutes, note, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            log_date,
            phase,
            float(minutes),
            mask_text(note)[:300],
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    )
    connection.commit()


def init_telegram_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS telegram_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account TEXT NOT NULL,
            message_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            tier INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            preview_masked TEXT NOT NULL,
            error_type TEXT,
            sent_at TEXT,
            UNIQUE(account, message_id, event_type)
        );

        CREATE INDEX IF NOT EXISTS idx_telegram_account_message
            ON telegram_notifications (account, message_id);
        """
    )
    connection.commit()


def init_seen_provider_ids(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS seen_provider_ids (
            account TEXT NOT NULL,
            provider_id TEXT NOT NULL,
            message_id TEXT NOT NULL,
            seen_at TEXT NOT NULL,
            PRIMARY KEY (account, provider_id)
        );

        CREATE INDEX IF NOT EXISTS idx_seen_provider_ids_message
            ON seen_provider_ids (account, message_id);
        """
    )
    connection.commit()


def mark_seen_provider_id(
    connection: sqlite3.Connection,
    account: str,
    provider_id: str,
    message_id: str,
    seen_at: str | None = None,
) -> None:
    if not provider_id:
        return
    now = seen_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection.execute(
        """
        INSERT INTO seen_provider_ids (account, provider_id, message_id, seen_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(account, provider_id) DO UPDATE SET
            message_id = excluded.message_id,
            seen_at = excluded.seen_at
        """,
        (account, provider_id, message_id, now),
    )
    connection.commit()


def was_seen_provider_id(
    connection: sqlite3.Connection, account: str, provider_id: str
) -> bool:
    if not provider_id:
        return False
    row = connection.execute(
        "SELECT 1 FROM seen_provider_ids WHERE account = ? AND provider_id = ?",
        (account, provider_id),
    ).fetchone()
    return row is not None


def record_telegram_notification(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    event_type: str,
    tier: int,
    status: str,
    preview_masked: str,
    error_type: str | None = None,
    sent_at: str | None = None,
) -> None:
    now = sent_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection.execute(
        """
        INSERT INTO telegram_notifications
            (account, message_id, event_type, tier, status, preview_masked, error_type, sent_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(account, message_id, event_type) DO UPDATE SET
            status = excluded.status,
            preview_masked = excluded.preview_masked,
            error_type = excluded.error_type,
            sent_at = excluded.sent_at
        """,
        (account, message_id, event_type, tier, status, preview_masked, error_type, now),
    )
    connection.commit()


def telegram_notified(
    connection: sqlite3.Connection, account: str, message_id: str, event_type: str
) -> bool:
    row = connection.execute(
        """
        SELECT status FROM telegram_notifications
        WHERE account = ? AND message_id = ? AND event_type = ?
        """,
        (account, message_id, event_type),
    ).fetchone()
    return row is not None and row["status"] == "sent"


def telegram_notifications_for_account(
    connection: sqlite3.Connection,
    account: str,
    limit: int = 30,
) -> list[sqlite3.Row]:
    return connection.execute(
        """
        SELECT * FROM telegram_notifications
        WHERE account = ?
        ORDER BY sent_at DESC, id DESC
        LIMIT ?
        """,
        (account, limit),
    ).fetchall()


def count_telegram_by_account(
    connection: sqlite3.Connection, account: str
) -> dict[str, int]:
    rows = connection.execute(
        """
        SELECT status, COUNT(*) AS cnt FROM telegram_notifications
        WHERE account = ?
        GROUP BY status
        """,
        (account,),
    ).fetchall()
    return {str(r["status"]): int(r["cnt"]) for r in rows}
