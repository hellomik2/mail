from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


CATEGORY_PERSONAL = "일반(미처리)"
CATEGORY_NORMAL = "보통"
CATEGORY_CHECK = "확인 필요"
CATEGORY_REPLY = "답장 필요"
CATEGORY_WORK = "작업 필요"
CATEGORY_AD = "광고성·스팸"

SUBTYPE_INFO = "정보 공유(확인만)"
SUBTYPE_REPLY = "답변 필요(초안 대상)"
SUBTYPE_AMBIGUOUS = "애매한 확인 필요"
SUBTYPE_ATTACHMENT = "첨부 확인 필요"
SUBTYPE_SCHEDULE = "일정 확인"

ACTION_NONE = "없음"
ACTION_INFO = "정보 확인"
ACTION_REPLY = "답장"
ACTION_WORK = "작업"

# 알림 시점: "immediate"(즉시), "listup_7am"(오전 7시 리스트업),
# "notify_6am"(오전 6시 알림), "none"(알림 없음)
ALERT_IMMEDIATE = "immediate"
ALERT_LISTUP_7AM = "listup_7am"
ALERT_NOTIFY_6AM = "notify_6am"
ALERT_NONE = "none"


@dataclass(frozen=True)
class AttachmentInfo:
    filename: str
    extension: str
    content_type: str = ""
    count: int = 1


@dataclass(frozen=True)
class MailMessage:
    message_id: str
    account: str
    account_type: str
    sender: str
    subject: str
    body_text: str = ""
    html_text: str = ""
    attachments: tuple[AttachmentInfo, ...] = ()
    recipients: tuple[str, ...] = ()
    received_at: Optional[datetime] = None
    labels: tuple[str, ...] = ()
    auto_sent: bool = False
    parse_failed: bool = False
    provider_id: str = ""


@dataclass(frozen=True)
class ClassificationResult:
    message_id: str
    account: str
    sender: str
    category: str
    reason: str
    confidence: float
    subject: str = ""
    subtype: str = ""
    action: str = ACTION_NONE
    high_risk_reasons: tuple[str, ...] = ()
    attachment_required: bool = False
    attachment_flag: str = ""
    visibility: str = "notify"
    ambiguity: bool = False
    alert_schedule: str = ALERT_NONE
    draft_eligible: bool = False
    draft_block_reasons: tuple[str, ...] = ()
    provider_id: str = ""
