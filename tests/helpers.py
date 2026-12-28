from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mailbot.config import AccountSettings
from mailbot.model import AttachmentInfo, MailMessage


def make_message(
    subject: str,
    body: str,
    sender: str = "client@example.com",
    attachments: tuple[AttachmentInfo, ...] = (),
    message_id: str = "<test-1@example.com>",
    account: str = "biz",
    recipients: tuple[str, ...] = ("biz@publikgasan.com",),
) -> MailMessage:
    return MailMessage(
        message_id=message_id,
        account=account,
        account_type="gmail",
        sender=sender,
        subject=subject,
        body_text=body,
        attachments=attachments,
        recipients=recipients,
    )


def make_account(
    allowed: tuple[str, ...] = ("client@example.com",),
    account_id: str = "biz",
) -> AccountSettings:
    return AccountSettings(
        id=account_id,
        address="biz@publikgasan.com",
        provider="gmail",
        allowed_senders=allowed,
        low_risk_types=("정보 공유(확인만)", "일정 확인"),
        draft_subtypes=("답변 필요(초안 대상)",),
    )


def write_config(path: Path, accounts: list[dict]) -> Path:
    import json

    settings = {
        "app": {"timezone": "Asia/Seoul", "poll_interval_seconds": 600, "max_messages_per_account_per_run": 25},
        "accounts": accounts,
        "limits": {"drafts_per_account_per_day": 5, "drafts_total_per_day": 10},
        "retention": {"body_days": 30, "audit_days": 180},
        "llm": {"enabled": False},
        "paths": {"db": str(path.with_suffix(".db"))},
    }
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
