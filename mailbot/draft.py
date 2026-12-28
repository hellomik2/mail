from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, replace
from pathlib import Path

from .config import AccountSettings, extract_email
from .draft_quota import (
    QuotaLimits,
    _reserve_candidate_locked,
    approve_draft as approve_reservation,
    cancel_draft as cancel_reservation,
    ensure_schema,
    usage_date as today_kst,
)
from .model import ClassificationResult, MailMessage
from .privacy import mask_text


STATUS_DRAFT = "초안"
STATUS_COPIED = "복사됨"
STATUS_APPROVED = "승인됨"
STATUS_CANCELLED = "취소됨"
STATUS_BLOCKED = "보류"

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z_]+)\s*\}\}")
_AMOUNT_RE = re.compile(r"\d[\d,.\s]*(?:억|만|천)?\s*(?:원|달러|USD|KRW|만원|억원|천만|백만)")
_DATE_RE = re.compile(r"\d{4}\s*년\s*\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?|\d{4}-\d{2}-\d{2}")
_PHONE_RE = re.compile(r"\b01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}\b")


class DraftPolicyError(ValueError):
    pass


@dataclass(frozen=True)
class Template:
    name: str
    greeting: str
    request: str
    next_action: str
    question: str
    closing: str


@dataclass(frozen=True)
class DraftPolicy:
    version: str
    enabled: bool
    max_draft_chars: int
    max_evidence_chars: int
    signature: str
    forbidden_terms: tuple[str, ...]
    templates: dict[str, tuple[Template, ...]]

    def templates_for(self, category: str) -> tuple[Template, ...]:
        return self.templates.get(category, ())


@dataclass(frozen=True)
class DraftCheck:
    name: str
    passed: bool
    reason: str = ""


@dataclass(frozen=True)
class Draft:
    message_id: str
    account_id: str
    usage_date: str
    reservation_id: int | None
    status: str
    text: str
    evidence: tuple[str, ...]
    checks: tuple[DraftCheck, ...]
    blockers: tuple[str, ...] = ()
    template_name: str = ""

    @property
    def allowed(self) -> bool:
        return self.status in {STATUS_DRAFT, STATUS_COPIED, STATUS_APPROVED} and not self.blockers


@dataclass(frozen=True)
class DraftResult:
    allowed: bool
    draft: Draft | None
    reasons: tuple[str, ...] = ()
    reservation_id: int | None = None


def _clean(value: str | None) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def _truncate(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: max(0, limit - 1)] + "…"


def load_draft_policy(path: str | Path) -> DraftPolicy:
    policy_path = Path(path)
    try:
        raw = json.loads(policy_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise DraftPolicyError(f"draft policy not found: {policy_path}") from exc
    except json.JSONDecodeError as exc:
        raise DraftPolicyError(f"draft policy is not valid JSON: {exc}") from exc

    if not isinstance(raw, dict):
        raise DraftPolicyError("draft policy must be an object")
    templates_raw = raw.get("templates")
    if not isinstance(templates_raw, dict) or not templates_raw:
        raise DraftPolicyError("draft policy needs a non-empty templates object")

    templates: dict[str, tuple[Template, ...]] = {}
    for category, items in templates_raw.items():
        if not isinstance(items, list) or not items:
            raise DraftPolicyError(f"templates.{category} must be a non-empty array")
        parsed: list[Template] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise DraftPolicyError(f"templates.{category}[{index}] must be an object")
            required = ("name", "greeting", "request", "next_action", "question", "closing")
            missing = [key for key in required if key not in item or not str(item[key]).strip()]
            if missing:
                raise DraftPolicyError(f"templates.{category}[{index}] missing: {', '.join(missing)}")
            parsed.append(
                Template(
                    name=str(item["name"]),
                    greeting=str(item["greeting"]),
                    request=str(item["request"]),
                    next_action=str(item["next_action"]),
                    question=str(item["question"]),
                    closing=str(item["closing"]),
                )
            )
        templates[str(category)] = tuple(parsed)

    forbidden = raw.get("forbidden_terms", [])
    if not isinstance(forbidden, list) or not all(isinstance(item, str) for item in forbidden):
        raise DraftPolicyError("forbidden_terms must be an array of strings")

    return DraftPolicy(
        version=str(raw.get("version", "0.0.0")),
        enabled=bool(raw.get("enabled", True)),
        max_draft_chars=int(raw.get("max_draft_chars", 1200)),
        max_evidence_chars=int(raw.get("max_evidence_chars", 160)),
        signature=str(raw.get("signature", "")),
        forbidden_terms=tuple(forbidden),
        templates=templates,
    )


def _context(message: MailMessage, result: ClassificationResult) -> dict[str, str]:
    return {
        "subject": mask_text(_clean(message.subject)) or "보내주신 요청",
        "sender_name": "고객님",
        "category": result.category,
        "action": result.action,
    }


def _render(template: Template, context: dict[str, str]) -> str:
    values = {
        "subject": context["subject"],
        "sender_name": context["sender_name"],
        "category": context["category"],
        "action": context["action"],
    }

    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise DraftPolicyError(f"unknown template placeholder: {key}")
        return values[key]

    text = "\n".join(
        [
            template.greeting,
            template.request,
            template.next_action,
            template.question,
            template.closing,
        ]
    )
    rendered = _PLACEHOLDER_RE.sub(replace, text)
    if "{{" in rendered or "}}" in rendered:
        raise DraftPolicyError("unrendered template placeholder")
    if _PLACEHOLDER_RE.search(rendered):
        raise DraftPolicyError("unrendered template placeholder")
    return rendered.replace("요청 요청", "요청").replace("문의 문의", "문의")


def _build_evidence(message: MailMessage, policy: DraftPolicy) -> tuple[str, ...]:
    evidence: list[str] = []
    subject = _clean(message.subject)
    if subject:
        evidence.append("제목: " + _truncate(mask_text(subject), policy.max_evidence_chars))
    body_lines = [line.strip() for line in (message.body_text or "").splitlines() if line.strip()]
    for line in body_lines[:2]:
        evidence.append("본문: " + _truncate(mask_text(line), policy.max_evidence_chars))
    return tuple(evidence)


def _run_checks(
    text: str,
    evidence: tuple[str, ...],
    policy: DraftPolicy,
) -> tuple[DraftCheck, ...]:
    checks: list[DraftCheck] = []
    checks.append(DraftCheck("원문 근거", bool(evidence), "원문 제목이나 본문이 없어요."))
    checks.append(
        DraftCheck(
            "길이",
            len(text) <= policy.max_draft_chars,
            f"초안이 {policy.max_draft_chars}자를 넘어요.",
        )
    )

    lowered = text.lower()
    found = [term for term in policy.forbidden_terms if term.lower() in lowered]
    checks.append(
        DraftCheck(
            "금지 표현",
            not found,
            "금지 표현: " + ", ".join(found) if found else "",
        )
    )

    amounts = _AMOUNT_RE.findall(text)
    checks.append(
        DraftCheck(
            "금액 없음",
            not amounts,
            "금액이 포함되어 있어요: " + ", ".join(amounts),
        )
    )

    dates = _DATE_RE.findall(text)
    grounded_dates = [
        date for date in dates if any(date.replace(" ", "") in item.replace(" ", "") for item in evidence)
    ]
    checks.append(
        DraftCheck(
            "날짜 근거",
            len(dates) == len(grounded_dates),
            "원문에 없는 날짜가 있어요.",
        )
    )

    phones = _PHONE_RE.findall(text)
    grounded_phones = [phone for phone in phones if any(phone in item for item in evidence)]
    checks.append(
        DraftCheck(
            "연락처 근거",
            len(phones) == len(grounded_phones),
            "원문에 없는 연락처가 있어요.",
        )
    )

    checks.append(
        DraftCheck(
            "템플릿 자리표시자",
            not _PLACEHOLDER_RE.search(text),
            "템플릿 자리표시자가 남았어요.",
        )
    )
    return tuple(checks)


def _prechecks(
    account: AccountSettings,
    result: ClassificationResult,
    message: MailMessage,
    policy: DraftPolicy,
) -> tuple[DraftCheck, ...]:
    allowed = extract_email(message.sender) in account.allowed_senders
    attachment_blocked = result.attachment_required or "첨부 내용 확인 필요" in result.draft_block_reasons
    return (
        DraftCheck("초안 생성 켜짐", policy.enabled, "초안 생성이 꺼져 있어요."),
        DraftCheck(
            "초안 가능 유형",
            result.subtype in account.draft_subtypes,
            f"'{result.subtype or '하위 유형'}'는 초안 대상이 아니에요.",
        ),
        DraftCheck("허용 발신자", allowed, "허용 발신자 목록에 없어요."),
        DraftCheck("첨부 없음", not attachment_blocked, "첨부 확인이 필요해요."),
        DraftCheck("고위험 아님", not result.high_risk_reasons, "고위험 유형이 있어요."),
    )


def build_draft(
    message: MailMessage,
    result: ClassificationResult,
    account: AccountSettings,
    policy: DraftPolicy,
    reservation_id: int | None,
    usage_date_value: str,
) -> Draft:
    prechecks = _prechecks(account, result, message, policy)
    evidence = _build_evidence(message, policy)
    all_checks = prechecks + (DraftCheck("원문 근거", bool(evidence), "원문 제목이나 본문이 없어요."),)
    blockers = tuple(check.reason for check in all_checks if not check.passed and check.reason)
    if blockers:
        return Draft(
            message_id=message.message_id,
            account_id=account.id,
            usage_date=usage_date_value,
            reservation_id=reservation_id,
            status=STATUS_BLOCKED,
            text="",
            evidence=evidence,
            checks=all_checks,
            blockers=blockers,
        )

    templates = policy.templates_for(result.category)
    if not templates:
        return Draft(
            message_id=message.message_id,
            account_id=account.id,
            usage_date=usage_date_value,
            reservation_id=reservation_id,
            status=STATUS_BLOCKED,
            text="",
            evidence=evidence,
            checks=all_checks,
            blockers=("이 분류 결과에 쓸 템플릿이 없어요.",),
        )

    context = _context(message, result)
    last_reason = "안전 템플릿이 없어요."
    for template in templates:
        try:
            text = _render(template, context)
        except DraftPolicyError as exc:
            last_reason = str(exc)
            continue
        if policy.signature:
            text = text.rstrip() + "\n\n" + policy.signature
        checks = _run_checks(text, evidence, policy)
        if all(check.passed for check in checks):
            return Draft(
                message_id=message.message_id,
                account_id=account.id,
                usage_date=usage_date_value,
                reservation_id=reservation_id,
                status=STATUS_DRAFT,
                text=text,
                evidence=evidence,
                checks=checks,
                template_name=template.name,
            )
        last_reason = next((check.reason for check in checks if not check.passed and check.reason), "안전 템플릿을 통과하지 못했어요.")

    return Draft(
        message_id=message.message_id,
        account_id=account.id,
        usage_date=usage_date_value,
        reservation_id=reservation_id,
        status=STATUS_BLOCKED,
        text="",
        evidence=evidence,
        checks=(),
        blockers=(last_reason,),
    )


def create_draft(
    connection: sqlite3.Connection,
    account: AccountSettings,
    message: MailMessage,
    result: ClassificationResult,
    policy: DraftPolicy,
    limits: QuotaLimits | None = None,
    usage_date_value: str | None = None,
) -> DraftResult:
    limits = limits or QuotaLimits()
    usage_date_value = usage_date_value or today_kst()
    ensure_schema(connection)

    prechecks = _prechecks(account, result, message, policy)
    blockers = tuple(check.reason for check in prechecks if not check.passed and check.reason)
    if blockers:
        return DraftResult(False, None, blockers, None)

    connection.execute("BEGIN IMMEDIATE")
    try:
        reservation = _reserve_candidate_locked(
            connection,
            account.id,
            message.message_id,
            usage_date_value,
            limits,
        )
        if not reservation.allowed:
            connection.rollback()
            return DraftResult(False, None, reservation.reasons, None)

        reservation_id = reservation.reservation["id"] if reservation.reservation is not None else None
        draft = build_draft(
            message,
            result,
            account,
            policy,
            reservation_id,
            usage_date_value,
        )
        if draft.status == STATUS_BLOCKED:
            connection.rollback()
            return DraftResult(False, None, draft.blockers, None)

        connection.commit()
        return DraftResult(True, draft, (), draft.reservation_id)
    except Exception:
        connection.rollback()
        raise


def copy_draft(draft: Draft) -> Draft:
    if draft.status not in {STATUS_DRAFT, STATUS_COPIED}:
        return draft
    return replace(draft, status=STATUS_COPIED)


def approve_draft(connection: sqlite3.Connection, draft: Draft) -> Draft:
    if draft.status not in {STATUS_DRAFT, STATUS_COPIED}:
        return draft
    if draft.reservation_id is None:
        return draft
    if not approve_reservation(connection, draft.account_id, draft.message_id, draft.usage_date):
        return draft
    return replace(draft, status=STATUS_APPROVED)


def cancel_draft(connection: sqlite3.Connection, draft: Draft) -> Draft:
    if draft.status not in {STATUS_DRAFT, STATUS_COPIED, STATUS_APPROVED}:
        return draft
    if not cancel_reservation(connection, draft.account_id, draft.message_id, draft.usage_date):
        return draft
    return replace(draft, status=STATUS_CANCELLED)


__all__ = [
    "STATUS_APPROVED",
    "STATUS_BLOCKED",
    "STATUS_CANCELLED",
    "STATUS_COPIED",
    "STATUS_DRAFT",
    "Draft",
    "DraftCheck",
    "DraftPolicy",
    "DraftPolicyError",
    "DraftResult",
    "Template",
    "approve_draft",
    "build_draft",
    "copy_draft",
    "create_draft",
    "load_draft_policy",
]