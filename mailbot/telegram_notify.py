from __future__ import annotations

import html
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any

from json import JSONDecodeError

from .privacy import mask_text
from .storage import (
    record_telegram_notification,
    telegram_notified,
    was_seen_provider_id,
)

TELEGRAM_BASE = "https://api.telegram.org/bot"
AUTH_COOLDOWN_HOURS = 6


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _masked_html(value: str) -> str:
    return html.escape(mask_text(value or ""))


def _build_message_text(
    account: str,
    sender: str,
    subject: str,
    body_preview: str,
    event_type: str,
    dashboard_url: str,
) -> str:
    lines = [
        f"📮 <b>[{account}] 새 메일 알림</b>",
        "",
        f"👤 발신자: <code>{_masked_html(sender)}</code>",
        f"📌 제목: <code>{_masked_html(subject)}</code>",
        "",
        f"📝 미리보기: {_masked_html(body_preview)}",
        "",
        f"🏷 분류: {_masked_html(event_type)}",
        "",
        "<a href='[DASHBOARD_LINK]'>대시보드에서 확인</a>",
    ]
    return "\n".join(lines)


def _replace_dashboard_link(text: str, dashboard_url: str) -> str:
    if not dashboard_url:
        return text
    parsed = urllib.parse.urlparse(dashboard_url)
    is_local = parsed.hostname in ("127.0.0.1", "localhost", "::1")
    link = f"http://127.0.0.1:8765" if is_local else dashboard_url
    placeholder = "[DASHBOARD_LINK]"
    if is_local:
        code_line = (
            f"\n\n<code>{link}/?account=...&amp;id=...</code>"
            f"<br><small>(로컬 전용 · 자동 발송 없음)</small>"
        )
        text = text.replace(placeholder, "대시보드에서 확인")
        text = text.replace(
            "<a href='대시보드에서 확인'>대시보드에서 확인</a>",
            code_line,
        )
        return text
    inline_url = f"{link}/?account=...&amp;id=..."
    return text.replace(placeholder, f'<a href="{inline_url}">대시보드에서 확인</a>')


def _build_auth_stopped_text(account: str, dashboard_url: str) -> str:
    lines = [
        f"🔐 <b>[{account}] 계정 인증 끊김</b>",
        "",
        "메일 확인이 중단되었어요. OS 키링에 저장된 자격 증명을 다시 확인해 주세요.",
        "",
        "<a href='[DASHBOARD_LINK]'>대시보드에서 상태 확인</a>",
    ]
    return "\n".join(lines)


def _send_request(
    bot_token: str,
    chat_id: str,
    text: str,
    disable_notification: bool,
    opener=None,
) -> dict[str, Any] | None:
    url = f"{TELEGRAM_BASE}{bot_token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_notification": disable_notification,
        "link_preview_options": {"is_disabled": True},
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    base_opener = opener if opener is not None else urllib.request
    try:
        with base_opener.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        return {"error": {"code": exc.code, "body": body}}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"error": {"code": 0, "body": str(exc)}}
    except JSONDecodeError as exc:
        return {"error": {"code": 0, "body": f"JSON 파싱 실패: {exc}"}}


def send_telegram(
    bot_token: str,
    chat_id: str,
    text: str,
    disable_notification: bool = False,
    opener=None,
) -> dict[str, Any]:
    result = _send_request(bot_token, chat_id, text, disable_notification, opener=opener)
    if result is None:
        result = {"error": {"code": 0, "body": "응답을 받지 못했어요"}}
    if "error" in result:
        return result
    return {"ok": True, "result": result.get("result", {})}


def build_notification_events(
    result,
    account_id: str,
    body_preview: str = "",
    seen_provider_ids=None,
) -> list[tuple[str, int, bool]]:
    """분류 결과 1건당 발송할 알림 이벤트 목록.

    반환: (event_type, tier, disable_notification) 튜플 목록.
    """
    events: list[tuple[str, int, bool]] = []
    if result.visibility == "none":
        return events

    is_high_risk = bool(result.high_risk_reasons) or bool(result.attachment_flag)
    is_reply = result.category == "답장 필요"
    is_work = result.category == "작업 필요"
    is_check = result.category == "확인 필요"

    if is_reply or is_work or is_high_risk:
        event_type = "reply_work_highrisk"
        tier = 1
        disable_notification = False
        events.append((event_type, tier, disable_notification))
    elif is_check:
        event_type = "check_needed"
        tier = 2
        disable_notification = True
        events.append((event_type, tier, disable_notification))

    return events


def should_send_auth_stopped(
    connection,
    account_id: str,
) -> bool:
    """계정별 auth_stopped 알림 쿨다운 확인.

    6시간 이내 동일 계정 auth_stopped 발송 이력이 있으면 재발송하지 않아요.
    """
    row = connection.execute(
        """
        SELECT sent_at FROM telegram_notifications
        WHERE account = ? AND event_type = 'auth_stopped'
        ORDER BY sent_at DESC
        LIMIT 1
        """,
        (account_id,),
    ).fetchone()
    if row is None or row["sent_at"] is None:
        return True
    try:
        last_sent = datetime.fromisoformat(row["sent_at"])
    except ValueError:
        return True
    if last_sent.tzinfo is None:
        last_sent = last_sent.replace(tzinfo=timezone.utc)
    cooldown = last_sent + timedelta(hours=AUTH_COOLDOWN_HOURS)
    return _utc_now() >= cooldown


def notify_run(
    connection,
    settings,
    results: list,
    account_id: str,
    body_preview_fn,
    bot_token: str,
    chat_id: str,
    dashboard_url: str,
    auth_stopped: bool = False,
    opener=None,
) -> dict[str, Any]:
    """1회 수집 결과 notifications 디스패치.

    반환: {"sent": [...], "bundled": [...], "skipped": [...], "failed": [...]}
    """
    from .model import ClassificationResult

    sent: list[str] = []
    bundled: list[str] = []
    skipped: list[str] = []
    failed: list[str] = []

    tier2_events: list[tuple[ClassificationResult, str]] = []

    for result in results:
        if result.visibility == "none":
            continue
        if telegram_notified(connection, account_id, result.message_id, "notification"):
            skipped.append(result.message_id)
            continue

        event_type = "notification"
        tier = 1 if (result.category in ("답장 필요", "작업 필요") or bool(result.high_risk_reasons) or bool(result.attachment_flag)) else 2
        disable_notification = tier != 1

        preview = body_preview_fn(result) if body_preview_fn else ""
        preview_masked = mask_text(preview)[:200]

        record_telegram_notification(
            connection,
            account_id,
            result.message_id,
            event_type,
            tier,
            "pending",
            preview_masked,
        )

        text = _build_message_text(
            account_id,
            result.sender,
            result.subject,
            preview,
            result.category,
            dashboard_url,
        )
        text = _replace_dashboard_link(text, dashboard_url)

        result_payload = send_telegram(bot_token, chat_id, text, disable_notification, opener=opener)
        if "ok" in result_payload:
            record_telegram_notification(
                connection,
                account_id,
                result.message_id,
                event_type,
                tier,
                "sent",
                preview_masked,
                sent_at=_utc_now().isoformat(timespec="seconds"),
            )
            if tier == 1:
                sent.append(result.message_id)
            else:
                bundled.append(result.message_id)
        else:
            record_telegram_notification(
                connection,
                account_id,
                result.message_id,
                event_type,
                tier,
                "failed",
                preview_masked,
                error_type=json.dumps(result_payload.get("error", {}), ensure_ascii=False)[:200],
            )
            failed.append(result.message_id)

    if auth_stopped and should_send_auth_stopped(connection, account_id):
        auth_text = _build_auth_stopped_text(account_id, dashboard_url)
        auth_text = _replace_dashboard_link(auth_text, dashboard_url)
        auth_result = send_telegram(bot_token, chat_id, auth_text, False, opener=opener)
        if "ok" in auth_result:
            record_telegram_notification(
                connection,
                account_id,
                "-",
                "auth_stopped",
                1,
                "sent",
                mask_text(f"{account_id} 인증 끊김")[:200],
                sent_at=_utc_now().isoformat(timespec="seconds"),
            )
            sent.append(f"auth_stopped:{account_id}")
        else:
            record_telegram_notification(
                connection,
                account_id,
                "-",
                "auth_stopped",
                1,
                "failed",
                mask_text(f"{account_id} 인증 끊김")[:200],
                error_type=json.dumps(auth_result.get("error", {}), ensure_ascii=False)[:200],
            )
            failed.append(f"auth_stopped:{account_id}")

    return {
        "sent": sent,
        "bundled": bundled,
        "skipped": skipped,
        "failed": failed,
    }
