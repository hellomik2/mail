from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import time

from .body_crypto import DPAPICrypto
from .classify import classify
from .config import Settings
from .draft_candidate import preview_draft_candidate
from .draft_quota import QuotaLimits, ensure_schema, usage_date
from .gateway import AuthError, GatewayError, PermanentError, RateLimitError, TransientError, build_gateway
from .model import ClassificationResult
from .storage import (
    audit,
    cleanup_audit,
    init_db,
    is_done,
    mark_failure,
    mark_seen_provider_id,
    record_message,
    record_run_metric,
    set_run_state,
    store_body,
    purge_expired_bodies,
    was_seen_provider_id,
)
from .secrets import CredentialError, SecretStore
from .telegram_notify import notify_run


@dataclass
class CollectOutcome:
    processed: list[ClassificationResult] = field(default_factory=list)
    duplicates: int = 0
    failures: list[tuple[str, str]] = field(default_factory=list)
    account_status: dict[str, str] = field(default_factory=dict)
    all_results: list[ClassificationResult] = field(default_factory=list)
    account_counts: dict[str, dict[str, int]] = field(default_factory=dict)
    draft_candidates: list[DraftCandidatePreview] = field(default_factory=list)
    duration_ms: int = 0
    mode: str = "normal"


@dataclass(frozen=True)
class DraftCandidatePreview:
    result: ClassificationResult
    allowed: bool
    reasons: tuple[str, ...]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run_once(
    settings: Settings,
    connection,
    secrets: SecretStore,
    include_filtered: bool = False,
    draft_candidates: bool = False,
    body_crypto=None,
    account_ids: tuple[str, ...] | None = None,
    mode: str = "normal",
) -> CollectOutcome:
    started_at = _now()
    started_mono = time.monotonic()
    init_db(connection)
    if draft_candidates:
        ensure_schema(connection)
    cleanup_audit(connection, int(settings.retention["audit_days"]))
    crypto = body_crypto or DPAPICrypto()
    outcome = CollectOutcome(mode=mode)
    limits = QuotaLimits(
        per_account=int(settings.limits["drafts_per_account_per_day"]),
        total=int(settings.limits["drafts_total_per_day"]),
    )
    usage_date_value = usage_date()
    pending: list[tuple[str, str]] = []
    limit = int(settings.app["max_messages_per_account_per_run"])
    selected_accounts = (
        [account for account in settings.accounts if account.id in account_ids]
        if account_ids is not None
        else list(settings.accounts)
    )
    for account in selected_accounts:
        outcome.account_counts[account.id] = {"processed": 0, "duplicates": 0, "failures": 0}

    for account in selected_accounts:
        try:
            gateway = build_gateway(account, secrets)
            skip_set: set[str] = set()

            # 게이트웨이가 set_seen_provider_ids를 지원하면 DB에서 조회한 provider_id 캐시를 주입
            if hasattr(gateway, "set_seen_provider_ids"):
                seen_rows = connection.execute(
                    "SELECT provider_id FROM seen_provider_ids WHERE account = ?",
                    (account.id,),
                ).fetchall()
                skip_set = {str(r["provider_id"]) for r in seen_rows if r["provider_id"]}
                gateway.set_seen_provider_ids(skip_set)

            duplicates_from_cache = 0

            def on_skipped(provider_id: str) -> None:
                nonlocal duplicates_from_cache
                duplicates_from_cache += 1
                outcome.duplicates += 1
                outcome.account_counts[account.id]["duplicates"] += 1

            # set_seen_provider_ids를 지원하는 게이트웨이에만 새 키워드 인자를 전달
            # (기존 단위 테스트의 FakeGateway 호환 유지)
            gateway_supports_cache = hasattr(gateway, "set_seen_provider_ids")
            if gateway_supports_cache:
                messages = gateway.fetch_new(
                    limit=limit,
                    skip_provider_ids=skip_set,
                    on_skipped=on_skipped,
                )
            else:
                messages = gateway.fetch_new(limit=limit)
        except (AuthError, CredentialError) as exc:
            outcome.account_status[account.id] = "auth_stopped"
            audit(connection, account.id, "-", "auth_stopped", detail=str(exc))
            set_run_state(connection, account.id, "auth_stopped", success=False)
            continue
        except (RateLimitError, TransientError) as exc:
            outcome.account_status[account.id] = "deferred"
            audit(connection, account.id, "-", "deferred", error_type=type(exc).__name__, detail=str(exc))
            set_run_state(connection, account.id, "deferred", success=False)
            continue
        except PermanentError as exc:
            outcome.account_status[account.id] = "error"
            audit(connection, account.id, "-", "permanent_error", error_type=type(exc).__name__, detail=str(exc))
            set_run_state(connection, account.id, "error", success=False)
            continue

        account_had_success = False
        for message in messages:
            if was_seen_provider_id(connection, account.id, message.message_id):
                outcome.duplicates += 1
                outcome.account_counts[account.id]["duplicates"] += 1
                continue
            if is_done(connection, message.account, message.message_id):
                outcome.duplicates += 1
                outcome.account_counts[account.id]["duplicates"] += 1
                mark_seen_provider_id(connection, account.id, message.message_id, message.message_id)
                continue
            try:
                msg_start = time.monotonic()
                result = classify(message, account)
                if message.body_text and message.body_text.strip():
                    try:
                        store_body(
                            connection,
                            message.account,
                            message.message_id,
                            message.body_text,
                            int(settings.retention["body_days"]),
                            crypto=crypto,
                        )
                    except Exception as exc:
                        mark_failure(
                            connection,
                            message,
                            type(exc).__name__,
                            str(exc),
                            _now(),
                            retryable=False,
                        )
                        outcome.failures.append((message.message_id, type(exc).__name__))
                        outcome.account_counts[account.id]["failures"] += 1
                        audit(
                            connection,
                            account.id,
                            message.message_id,
                            "failed",
                            error_type=type(exc).__name__,
                            detail=str(exc),
                        )
                        continue
                record_message(connection, message, result, _now())
                mark_seen_provider_id(connection, account.id, message.message_id, message.message_id)
                msg_ms = int((time.monotonic() - msg_start) * 1000)
                audit(
                    connection,
                    account.id,
                    message.message_id,
                    "classified",
                    category=result.category,
                    subtype=result.subtype,
                    draft_eligible=result.draft_eligible,
                    detail=f"mode={mode};duration_ms={msg_ms}",
                )
                outcome.processed.append(result)
                outcome.all_results.append(result)
                outcome.account_counts[account.id]["processed"] += 1
                account_had_success = True
                if draft_candidates:
                    preview = preview_draft_candidate(
                        connection,
                        account,
                        result,
                        usage_date_value,
                        limits,
                        tuple(pending),
                    )
                    outcome.draft_candidates.append(
                        DraftCandidatePreview(result, preview.allowed, preview.reasons)
                    )
                    pending.append((account.id, message.message_id))
            except Exception as exc:
                retryable = isinstance(exc, (RateLimitError, TransientError))
                mark_failure(
                    connection,
                    message,
                    type(exc).__name__,
                    str(exc),
                    _now(),
                    retryable=retryable,
                )
                outcome.failures.append((message.message_id, type(exc).__name__))
                outcome.account_counts[account.id]["failures"] += 1
                audit(
                    connection,
                    account.id,
                    message.message_id,
                    "failed",
                    error_type=type(exc).__name__,
                    detail=str(exc),
                )

        if account_had_success or not messages:
            outcome.account_status[account.id] = "ok"
            set_run_state(connection, account.id, "ok", success=True)
        else:
            outcome.account_status[account.id] = "no_new"

    purge_expired_bodies(connection)
    outcome.duration_ms = int((time.monotonic() - started_mono) * 1000)
    record_run_metric(
        connection,
        started_at=started_at,
        finished_at=_now(),
        duration_ms=outcome.duration_ms,
        mode=mode,
        processed_count=len(outcome.processed),
        duplicate_count=outcome.duplicates,
        failure_count=len(outcome.failures),
        account_status=outcome.account_status,
    )

    _dispatch_telegram(
        connection, settings, secrets, outcome
    )
    return outcome


def _dispatch_telegram(
    connection,
    settings,
    secrets: SecretStore | None,
    outcome: CollectOutcome,
) -> None:
    if secrets is None:
        return
    from .secrets import CredentialError
    from .telegram_notify import notify_run

    try:
        bot_token = secrets.get("telegram", "bot_token")
        chat_id = secrets.get("telegram", "chat_id")
    except CredentialError:
        return

    if not bot_token or not chat_id:
        return

    dashboard_url = settings.raw.get("telegram", {}).get("dashboard_url", "") if settings.raw else ""

    for account in settings.accounts:
        account_results = [
            r for r in outcome.all_results
            if r.account == account.id and r.visibility != "none"
        ]
        if not account_results:
            continue
        body_preview_fn = None

        def _preview(r: ClassificationResult) -> str:
            return r.subject or ""

        auth_stopped = outcome.account_status.get(account.id) == "auth_stopped"
        notify_run(
            connection,
            settings,
            account_results,
            account.id,
            _preview,
            bot_token,
            chat_id,
            dashboard_url,
            auth_stopped=auth_stopped,
        )
