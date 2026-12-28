from __future__ import annotations

import html
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import quote
from datetime import datetime, timedelta, timezone
from typing import Any

from json import JSONDecodeError

from .privacy import mask_text
from .storage import (
    record_telegram_notification,
    telegram_notified,
    was_seen_provider_id,
)
from .model import ALERT_IMMEDIATE, ALERT_LISTUP_7AM, ALERT_NOTIFY_6AM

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
    tier: int = 2,
) -> str:
    safe_sender = html.escape(sender or "")
    safe_subject = html.escape((subject or "Re: 메일")[:200])
    reply_link = f"mailto:{safe_sender}?subject=Re: {safe_subject}"
    if tier == 1:
        sender_display = f"<code>{safe_sender}</code>"
    else:
        sender_display = f"<code>{_masked_html(sender)}</code>"
    lines = [
        f"📮 <b>[{account}] 새 메일 알림</b>",
        "",
        f"👤 발신자: {sender_display}",
        f"📌 제목: <code>{_masked_html(subject)}</code>",
        "",
        f"📝 미리보기: {_masked_html(body_preview)}",
        "",
        f"🏷 분류: {_masked_html(event_type)}",
    ]
    return "\n".join(lines)


def _build_auth_stopped_text(account: str, dashboard_url: str) -> str:
    link = dashboard_url or "http://127.0.0.1:8765"
    lines = [
        f"🔐 <b>[{account}] 계정 인증 끊김</b>",
        "",
        "메일 확인이 중단되었어요. OS 키링에 저장된 자격 증명을 다시 확인해 주세요.",
        "",
        f"<a href='{link}'>대시보드에서 상태 확인</a>",
    ]
    return "\n".join(lines)


def _send_request(
    bot_token: str,
    chat_id: str,
    text: str,
    disable_notification: bool,
    reply_markup: dict | None = None,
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
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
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
    reply_markup: dict | None = None,
    opener=None,
) -> dict[str, Any]:
    result = _send_request(bot_token, chat_id, text, disable_notification, reply_markup=reply_markup, opener=opener)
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
    alert_schedule에 따라 즉시/리스트업/오전알림/없음으로 구분해요.
    """
    from .model import ClassificationResult

    events: list[tuple[str, int, bool]] = []
    if result.visibility == "none":
        return events

    alert = result.alert_schedule

    if alert == ALERT_IMMEDIATE:
        event_type = "immediate"
        tier = 1
        disable_notification = False
        events.append((event_type, tier, disable_notification))
    elif alert == ALERT_LISTUP_7AM:
        event_type = "listup_7am"
        tier = 2
        disable_notification = True
        events.append((event_type, tier, disable_notification))
    elif alert == ALERT_NOTIFY_6AM:
        event_type = "notify_6am"
        tier = 3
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

        event_type = result.alert_schedule or "notification"
        if event_type == ALERT_IMMEDIATE:
            tier = 1
            disable_notification = False
        elif event_type == ALERT_LISTUP_7AM:
            tier = 2
            disable_notification = True
        elif event_type == ALERT_NOTIFY_6AM:
            tier = 3
            disable_notification = True
        else:
            tier = 2
            disable_notification = True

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
            tier=tier,
        )

        account_address = ""
        account_provider = "gmail"
        if settings is not None:
            try:
                acc = settings.account(account_id)
                account_address = acc.address
                account_provider = acc.provider
            except Exception:
                account_address = ""

        provider_id = (getattr(result, "provider_id", "") or "").strip()
        clean_msgid = (result.message_id or "").strip().strip("<>")
        raw_sender = (result.sender or "").strip()
        raw_subject = (result.subject or "Re: 메일").strip()[:200]
        if account_provider == "naver":
            mail_body_url = "https://mail.naver.com/"
            reply_url = "https://mail.naver.com/"
        else:
            auth_qs = f"?authuser={quote(account_address, safe='')}" if account_address else "/u/0/"
            prefix = auth_qs.lstrip("/") if auth_qs.startswith("/") else auth_qs
            if provider_id:
                mail_body_url = f"https://mail.google.com/mail/{prefix}#all/{quote(provider_id, safe='')}"
            elif clean_msgid:
                search_q = quote(f"rfc822msgid:{clean_msgid}", safe="")
                mail_body_url = f"https://mail.google.com/mail/{prefix}#search/{search_q}"
            else:
                mail_body_url = f"https://mail.google.com/mail/{prefix}#inbox"
            gmail_reply_params = {
                "view": "cm",
                "fs": "1",
                "to": raw_sender,
                "su": f"Re: {raw_subject}",
            }
            if account_address:
                gmail_reply_params["authuser"] = account_address
            reply_url = "https://mail.google.com/mail/?" + urllib.parse.urlencode(gmail_reply_params)

        reply_markup = {
            "inline_keyboard": [
                [
                    {"text": "📖 메일 본문 보기", "url": mail_body_url},
                    {"text": "📧 답장하기", "url": reply_url},
                ]
            ]
        }

        result_payload = send_telegram(
            bot_token, chat_id, text, disable_notification,
            reply_markup=reply_markup, opener=opener,
        )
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


def pending_for_schedule(
    connection,
    account_id: str,
    event_type: str,
) -> list[tuple[int, str, str, str, int, str, str]]:
    """지정한 이벤트 유형으로 아직 발송 안 된 대기 건 목록.

    반환: (row_id, message_id, event_type, preview_text, tier, sender, subject) 목록.
    sender/subject는 messages 테이블 LEFT JOIN으로 가져오며, 없으면 빈 문자열.
    """
    rows = connection.execute(
        """
        SELECT tn.id, tn.message_id, tn.event_type, tn.preview_text, tn.tier,
               m.sender, m.subject
        FROM telegram_notifications AS tn
        LEFT JOIN messages AS m
            ON m.account = tn.account AND m.message_id = tn.message_id
        WHERE tn.account = ? AND tn.event_type = ? AND tn.status = 'pending'
        ORDER BY tn.id
        """,
        (account_id, event_type),
    ).fetchall()
    return [
        (
            row["id"],
            row["message_id"],
            row["event_type"],
            row["preview_text"] or "",
            row["tier"],
            row["sender"] or "",
            row["subject"] or "",
        )
        for row in rows
    ]


def send_pending_batch(
    connection,
    bot_token: str,
    chat_id: str,
    account_id: str,
    event_type: str,
    message_builder,
    max_per_batch: int = 20,
    opener=None,
) -> dict[str, Any]:
    """대기 중인 배치 알림을 한 번에 발송해요.

    message_builder: (message_id, subject, sender, preview, account_id) -> dict
        {"text": str, "reply_markup": dict | None}
    반환: {"sent": [...], "failed": [...], "skipped": [...]}
    """
    pending = pending_for_schedule(connection, account_id, event_type)
    if not pending:
        return {"sent": [], "failed": [], "skipped": []}

    sent: list[str] = []
    failed: list[str] = []
    skipped: list[str] = []

    for row_id, message_id, _et, preview_text, tier, sender, subject in pending:
        if len(sent) + len(failed) >= max_per_batch:
            skipped.append(message_id)
            continue

        mb_result = message_builder(
            message_id=message_id,
            subject=subject,
            sender=sender,
            preview=preview_text,
            account_id=account_id,
            tier=tier,
        )
        if isinstance(mb_result, dict):
            text = mb_result["text"]
            reply_markup = mb_result.get("reply_markup")
        else:
            text = mb_result
            reply_markup = None

        result = send_telegram(
            bot_token, chat_id, text, False,
            reply_markup=reply_markup, opener=opener,
        )
        if "ok" in result:
            connection.execute(
                "UPDATE telegram_notifications SET status = 'sent', sent_at = ? WHERE id = ?",
                (_utc_now().isoformat(timespec="seconds"), row_id),
            )
            sent.append(message_id)
        else:
            connection.execute(
                "UPDATE telegram_notifications SET status = 'failed', error_type = ? WHERE id = ?",
                (json.dumps(result.get("error", {}), ensure_ascii=False)[:200], row_id),
            )
            failed.append(message_id)

    return {"sent": sent, "failed": failed, "skipped": skipped}


def build_listup_digest_text(
    slot_label: str,
    subtitle: str,
    timestamp_label: str,
    items: list[dict[str, str]],
    excluded_spam_count: int = 0,
    dashboard_url: str = "http://127.0.0.1:8765",
) -> str:
    """오전 7시 · 오후 7시 리스트업 요약 텔레그램 HTML 메시지를 조립해요."""
    icon = "🌅" if "오전" in slot_label else "🌇"
    lines = [
        f"{icon} <b>[{html.escape(slot_label)} · 테스트] {html.escape(subtitle)} {len(items)}건</b>",
        f"📅 {html.escape(timestamp_label)} · 3개 계정 통합 요약",
        "",
    ]

    counts = {"답장 필요": 0, "작업 필요": 0, "확인 필요": 0}
    for idx, item in enumerate(items, start=1):
        account = html.escape(item.get("account", ""))
        category = item.get("category", "확인 필요")
        if category in counts:
            counts[category] += 1
        cat_safe = html.escape(category)
        subject_safe = _masked_html(item.get("subject", ""))
        sender_safe = _masked_html(item.get("sender", ""))
        time_safe = html.escape(item.get("received_time", ""))
        lines.append(f"<b>{idx}.</b> <code>[{account}]</code> <b>{cat_safe}</b> · {subject_safe}")
        lines.append(f"   └ <i>{sender_safe}</i> · {time_safe}")

    lines.append("")
    summary_parts = [
        f"답장 {counts['답장 필요']}",
        f"작업 {counts['작업 필요']}",
        f"확인 {counts['확인 필요']}",
    ]
    spam_note = f" (광고·스팸 {excluded_spam_count}건 자동 제외)" if excluded_spam_count else ""
    lines.append(f"📊 <b>요약</b>: {' · '.join(summary_parts)}{spam_note}")
    lines.append(f"💡 상세 확인: 로컬 대시보드 (<code>{html.escape(dashboard_url or 'http://127.0.0.1:8765')}</code>)")
    return "\n".join(lines)


def build_listup_digest_markup(settings=None) -> dict[str, Any]:
    """리스트업 하단 메일함 바로가기 버튼(유효한 HTTPS URL만 사용)."""
    addresses = {
        "biz": "biz@publikgasan.com",
        "ollegim": "ollegim@gmail.com",
    }
    if settings is not None:
        for acc_id in ("biz", "ollegim"):
            try:
                acc = settings.account(acc_id)
                if acc.address:
                    addresses[acc_id] = acc.address
            except Exception:
                pass
    return {
        "inline_keyboard": [
            [
                {
                    "text": "📬 biz 메일함",
                    "url": f"https://mail.google.com/mail/?authuser={quote(addresses['biz'], safe='')}#inbox",
                },
                {
                    "text": "📬 ollegim 메일함",
                    "url": f"https://mail.google.com/mail/?authuser={quote(addresses['ollegim'], safe='')}#inbox",
                },
                {
                    "text": "📬 네이버 메일함",
                    "url": "https://mail.naver.com/",
                },
            ]
        ]
    }

