from __future__ import annotations

import html
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .collector import run_once as run_collect
from .config import Settings
from .secrets import SecretStore
from .storage import connect, init_db
from .telegram_notify import send_pending_batch, build_notification_events
from .model import ClassificationResult, ALERT_LISTUP_7AM, ALERT_NOTIFY_6AM

KST = ZoneInfo("Asia/Seoul")


def kst_now() -> datetime:
    return datetime.now(KST)


def daily_key(moment: datetime | None = None) -> str:
    current = (moment or kst_now()).astimezone(KST)
    return current.date().isoformat()


def run_once(
    settings: Settings,
    db_path: str,
    secrets: SecretStore,
    include_filtered: bool = False,
    mode: str = "normal",
):
    connection = connect(db_path)
    init_db(connection)
    try:
        return run_collect(
            settings,
            connection,
            secrets,
            include_filtered=include_filtered,
            mode=mode,
        )
    finally:
        connection.close()


def send_scheduled_notifications(
    settings: Settings,
    db_path: str,
    secrets: SecretStore,
    event_type: str,
) -> dict[str, Any]:
    """지정한 이벤트 유형의 대기 중인 알림을 한 번에 발송해요.

    반환: {"sent": [...], "failed": [...], "skipped": [...]}
    """
    from typing import Any

    connection = connect(db_path)
    init_db(connection)
    try:
        bot_token = secrets.get("telegram", "bot_token")
        chat_id = secrets.get("telegram", "chat_id")
    except Exception:
        connection.close()
        return {"sent": [], "failed": [], "error": "텔레그램 설정 없음"}

    if not bot_token or not chat_id:
        connection.close()
        return {"sent": [], "failed": [], "error": "텔레그램 토큰 또는 채팅 ID 없음"}

    results: dict[str, Any] = {"sent": [], "failed": []}

    limits = settings.raw.get("telegram", {}).get("batch_limits", {}) if settings.raw else {}
    default_limit = limits.get("default", 20)

    for account in settings.accounts:
        def build_message(
            message_id: str,
            subject: str,
            sender: str,
            preview: str,
            account_id: str,
            tier: int = 2,
        ) -> dict:
            from .telegram_notify import _build_message_text

            text = _build_message_text(
                account_id,
                sender,
                subject,
                preview,
                event_type,
                tier=tier,
            )
            reply_markup = None
            if sender and subject:
                from urllib.parse import quote
                safe_sender = html.escape(sender or "")
                safe_subject = html.escape((subject or "Re: 메일")[:200])
                mailto_url = f"mailto:{safe_sender}?subject=Re: {safe_subject}"
                reply_markup = {
                    "inline_keyboard": [
                        [{"text": "📧 답장하기 (메일 앱)", "url": mailto_url}]
                    ]
                }
            return {"text": text, "reply_markup": reply_markup}

        max_per_batch = limits.get(event_type, default_limit)
        batch_result = send_pending_batch(
            connection,
            bot_token,
            chat_id,
            account.id,
            event_type,
            build_message,
            max_per_batch=max_per_batch,
        )
        results["sent"].extend(batch_result.get("sent", []))
        results["failed"].extend(batch_result.get("failed", []))
        results.setdefault("skipped", [])
        results["skipped"].extend(batch_result.get("skipped", []))

    connection.close()
    return results


def send_7am_listup(
    settings: Settings,
    db_path: str,
    secrets: SecretStore,
) -> dict[str, Any]:
    """오전 7시 리스트업: 매물 등록 등 7AM 알림 대상 건을 한 번에 발송해요."""
    return send_scheduled_notifications(settings, db_path, secrets, ALERT_LISTUP_7AM)


def send_6am_notification(
    settings: Settings,
    db_path: str,
    secrets: SecretStore,
) -> dict[str, Any]:
    """오전 6시 알림: 광고성·서비스 감시실패 등 6AM 알림 대상 건을 한 번에 발송해요."""
    return send_scheduled_notifications(settings, db_path, secrets, ALERT_NOTIFY_6AM)


def daemon(
    settings: Settings,
    db_path: str,
    secrets: SecretStore,
    include_filtered: bool = False,
    mode: str = "normal",
) -> None:
    interval = int(settings.app["poll_interval_seconds"])
    print(f"{interval}초 간격으로 새 메일을 확인해요({mode}). 실행 위치: {db_path}")
    print("자동 발송은 하지 않아요. Ctrl+C로 멈춰요.")
    while True:
        started = time.monotonic()
        try:
            outcome = run_once(
                settings,
                db_path,
                secrets,
                include_filtered=include_filtered,
                mode=mode,
            )
            print(
                f"[{kst_now():%Y-%m-%d %H:%M:%S}] 처리 {len(outcome.processed)}건, "
                f"중복 {outcome.duplicates}건, 실패 {len(outcome.failures)}건"
            )
            for account, status in outcome.account_status.items():
                print(f"  계정 {account}: {status}")
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            print(f"[{kst_now():%Y-%m-%d %H:%M:%S}] 실행 보류: {type(exc).__name__}: {exc}")
        elapsed = time.monotonic() - started
        remaining = max(0, interval - elapsed)
        if remaining:
            time.sleep(remaining)
