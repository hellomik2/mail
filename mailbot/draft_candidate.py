from __future__ import annotations

import sqlite3
from dataclasses import dataclass

from .config import AccountSettings
from .draft_quota import (
    QuotaLimits,
    active_counts,
    quota_decision,
    reserve_candidate,
)
from .model import ClassificationResult


@dataclass(frozen=True)
class DraftCandidateDecision:
    allowed: bool
    reasons: tuple[str, ...]
    account_active: int
    total_active: int
    reservation_id: int | None
    idempotent: bool = False


def _active_counts(
    connection: sqlite3.Connection,
    account: AccountSettings,
    usage_date_value: str,
) -> tuple[int, int]:
    return active_counts(connection, account.id, usage_date_value)


def _base_reasons(
    result: ClassificationResult,
    account: AccountSettings,
) -> list[str]:
    if result.subtype not in account.draft_subtypes:
        reasons = [
            "저위험이지만 초안 대상이 아님"
            if result.subtype in account.low_risk_types
            else "초안 가능 유형이 아님"
        ]
        for reason in result.draft_block_reasons:
            if reason not in reasons:
                reasons.append(reason)
        return reasons
    if not result.draft_eligible:
        return list(result.draft_block_reasons) or ["초안 불가"]
    return []


def preview_draft_candidate(
    connection: sqlite3.Connection,
    account: AccountSettings,
    result: ClassificationResult,
    usage_date_value: str,
    limits: QuotaLimits = QuotaLimits(),
    pending: tuple[tuple[str, str], ...] = (),
) -> DraftCandidateDecision:
    """Check without reserving: no draft row and no quota reservation is written."""

    reasons = _base_reasons(result, account)
    account_active, total_active = _active_counts(connection, account, usage_date_value)
    if pending:
        pending_account = sum(1 for item_account, _ in pending if item_account == account.id)
        account_active += pending_account
        total_active += len(pending)
    if not reasons:
        decision = quota_decision(account_active, total_active, limits)
        if not decision.allowed:
            reasons = list(decision.reasons)
    return DraftCandidateDecision(
        not reasons,
        tuple(reasons),
        account_active,
        total_active,
        None,
    )


def decide_draft_candidate(
    connection: sqlite3.Connection,
    account: AccountSettings,
    result: ClassificationResult,
    usage_date_value: str,
    limits: QuotaLimits = QuotaLimits(),
) -> DraftCandidateDecision:
    account_active, total_active = _active_counts(connection, account, usage_date_value)
    reasons = _base_reasons(result, account)
    if reasons:
        return DraftCandidateDecision(False, tuple(reasons), account_active, total_active, None)

    reservation = reserve_candidate(
        connection,
        account.id,
        result.message_id,
        usage_date_value,
        limits,
    )
    account_active, total_active = _active_counts(connection, account, usage_date_value)
    if not reservation.allowed:
        return DraftCandidateDecision(
            False,
            reservation.reasons,
            account_active,
            total_active,
            None,
            reservation.idempotent,
        )
    reservation_id = reservation.reservation["id"] if reservation.reservation is not None else None
    return DraftCandidateDecision(
        True,
        (),
        account_active,
        total_active,
        reservation_id,
        reservation.idempotent,
    )