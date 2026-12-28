from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo


KST = ZoneInfo("Asia/Seoul")


@dataclass(frozen=True)
class QuotaLimits:
    per_account: int = 5
    total: int = 10


@dataclass(frozen=True)
class QuotaDecision:
    allowed: bool
    reasons: tuple[str, ...]
    account_active: int
    total_active: int


def usage_date(moment: datetime | None = None) -> str:
    current = moment or datetime.now(KST)
    if current.tzinfo is None:
        current = current.replace(tzinfo=KST)
    return current.astimezone(KST).date().isoformat()


def quota_decision(
    account_active: int,
    total_active: int,
    limits: QuotaLimits = QuotaLimits(),
) -> QuotaDecision:
    reasons: list[str] = []
    if account_active >= limits.per_account:
        reasons.append(f"계정 상한 {limits.per_account} 도달")
    if total_active >= limits.total:
        reasons.append(f"전체 상한 {limits.total} 도달")
    return QuotaDecision(not reasons, tuple(reasons), account_active, total_active)


def ensure_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS draft_reservations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account TEXT NOT NULL,
            message_id TEXT NOT NULL,
            usage_date TEXT NOT NULL,
            created_at TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            UNIQUE(account, message_id)
        );
        CREATE INDEX IF NOT EXISTS idx_draft_usage
            ON draft_reservations (usage_date, account);
        """
    )
    connection.commit()


def _counts(
    connection: sqlite3.Connection,
    account: str,
    usage_date_value: str,
) -> tuple[int, int]:
    row = connection.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN status != 'cancelled' THEN 1 ELSE 0 END), 0) AS total_active
        FROM draft_reservations
        WHERE usage_date = ?
        """,
        (usage_date_value,),
    ).fetchone()
    account_row = connection.execute(
        """
        SELECT COALESCE(SUM(CASE WHEN status != 'cancelled' THEN 1 ELSE 0 END), 0) AS account_active
        FROM draft_reservations
        WHERE usage_date = ? AND account = ?
        """,
        (usage_date_value, account),
    ).fetchone()
    return int(account_row["account_active"]), int(row["total_active"])


def reserve_draft(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    usage_date_value: str,
    limits: QuotaLimits = QuotaLimits(),
) -> tuple[sqlite3.Row | None, bool, tuple[str, ...]]:
    connection.execute("BEGIN IMMEDIATE")
    try:
        existing = connection.execute(
            "SELECT * FROM draft_reservations WHERE account = ? AND message_id = ?",
            (account, message_id),
        ).fetchone()
        if existing is not None:
            connection.commit()
            return existing, False, ("이미 예약됨",)

        account_active, total_active = _counts(connection, account, usage_date_value)
        decision = quota_decision(account_active, total_active, limits)
        if not decision.allowed:
            connection.commit()
            return None, False, decision.reasons

        cursor = connection.execute(
            """
            INSERT INTO draft_reservations (account, message_id, usage_date, created_at, status)
            VALUES (?, ?, ?, ?, 'active')
            """,
            (account, message_id, usage_date_value, datetime.now(KST).isoformat(timespec="seconds")),
        )
        reservation = connection.execute(
            "SELECT * FROM draft_reservations WHERE id = ?",
            (cursor.lastrowid,),
        ).fetchone()
        connection.commit()
        return reservation, True, ()
    except Exception:
        connection.rollback()
        raise


@dataclass(frozen=True)
class CandidateReservation:
    reservation: sqlite3.Row | None
    allowed: bool
    reasons: tuple[str, ...]
    idempotent: bool = False


def _reserve_candidate_locked(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    usage_date_value: str,
    limits: QuotaLimits,
) -> CandidateReservation:
    """Reserve inside the caller's transaction; the caller commits or rolls back."""

    existing = connection.execute(
        "SELECT * FROM draft_reservations WHERE account = ? AND message_id = ?",
        (account, message_id),
    ).fetchone()
    if existing is not None:
        if existing["usage_date"] == usage_date_value and existing["status"] in {"active", "approved"}:
            return CandidateReservation(existing, True, ("이미 예약됨",), True)
        if existing["status"] == "cancelled":
            return CandidateReservation(existing, False, ("취소된 예약은 다시 예약할 수 없어요",), False)
        if existing["status"] in {"active", "approved"}:
            previous_date = existing["usage_date"]
            connection.execute(
                "UPDATE draft_reservations SET usage_date = ?, created_at = ? WHERE id = ?",
                (usage_date_value, datetime.now(KST).isoformat(timespec="seconds"), existing["id"]),
            )
            refreshed = connection.execute(
                "SELECT * FROM draft_reservations WHERE id = ?",
                (existing["id"],),
            ).fetchone()
            account_active, total_active = _counts(connection, account, usage_date_value)
            decision = quota_decision(account_active, total_active, limits)
            if not decision.allowed:
                connection.execute(
                    "UPDATE draft_reservations SET usage_date = ?, created_at = ? WHERE id = ?",
                    (previous_date, existing["created_at"], existing["id"]),
                )
                return CandidateReservation(None, False, decision.reasons, False)
            return CandidateReservation(refreshed, True, (), True)
        return CandidateReservation(existing, False, ("다른 사용일 예약과 충돌해요",), False)

    account_active, total_active = _counts(connection, account, usage_date_value)
    decision = quota_decision(account_active, total_active, limits)
    if not decision.allowed:
        return CandidateReservation(None, False, decision.reasons, False)

    cursor = connection.execute(
        """
        INSERT INTO draft_reservations (account, message_id, usage_date, created_at, status)
        VALUES (?, ?, ?, ?, 'active')
        """,
        (account, message_id, usage_date_value, datetime.now(KST).isoformat(timespec="seconds")),
    )
    reservation = connection.execute(
        "SELECT * FROM draft_reservations WHERE id = ?",
        (cursor.lastrowid,),
    ).fetchone()
    return CandidateReservation(reservation, True, (), False)


def reserve_candidate(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    usage_date_value: str,
    limits: QuotaLimits = QuotaLimits(),
) -> CandidateReservation:
    connection.execute("BEGIN IMMEDIATE")
    try:
        reservation = _reserve_candidate_locked(
            connection,
            account,
            message_id,
            usage_date_value,
            limits,
        )
        connection.commit()
        return reservation
    except Exception:
        connection.rollback()
        raise


def cancel_draft(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    usage_date_value: str,
) -> bool:
    connection.execute("BEGIN IMMEDIATE")
    try:
        cursor = connection.execute(
            """
            UPDATE draft_reservations
            SET status = 'cancelled'
            WHERE account = ? AND message_id = ? AND usage_date = ? AND status != 'cancelled'
            """,
            (account, message_id, usage_date_value),
        )
        connection.commit()
        return cursor.rowcount > 0
    except Exception:
        connection.rollback()
        raise


def approve_draft(
    connection: sqlite3.Connection,
    account: str,
    message_id: str,
    usage_date_value: str,
) -> bool:
    connection.execute("BEGIN IMMEDIATE")
    try:
        cursor = connection.execute(
            """
            UPDATE draft_reservations
            SET status = 'approved'
            WHERE account = ? AND message_id = ? AND usage_date = ? AND status = 'active'
            """,
            (account, message_id, usage_date_value),
        )
        connection.commit()
        return cursor.rowcount > 0
    except Exception:
        connection.rollback()
        raise


def active_counts(
    connection: sqlite3.Connection,
    account: str,
    usage_date_value: str,
) -> tuple[int, int]:
    row = connection.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN status != 'cancelled' THEN 1 ELSE 0 END), 0) AS total_active
        FROM draft_reservations
        WHERE usage_date = ?
        """,
        (usage_date_value,),
    ).fetchone()
    account_row = connection.execute(
        """
        SELECT COALESCE(SUM(CASE WHEN status != 'cancelled' THEN 1 ELSE 0 END), 0) AS account_active
        FROM draft_reservations
        WHERE usage_date = ? AND account = ?
        """,
        (usage_date_value, account),
    ).fetchone()
    return int(account_row["account_active"]), int(row["total_active"])


def account_for_summary(connection: sqlite3.Connection, usage_date_value: str) -> str:
    row = connection.execute(
        "SELECT account FROM draft_reservations WHERE usage_date = ? LIMIT 1",
        (usage_date_value,),
    ).fetchone()
    return row["account"] if row is not None else ""
