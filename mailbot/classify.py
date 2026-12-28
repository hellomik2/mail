from __future__ import annotations

import re
from dataclasses import replace

from .config import AccountSettings, extract_email
from .content import analyze_content
from .model import (
    ACTION_INFO,
    ACTION_NONE,
    ACTION_REPLY,
    ACTION_WORK,
    ALERT_IMMEDIATE,
    ALERT_LISTUP_7AM,
    ALERT_NOTIFY_6AM,
    ALERT_NONE,
    CATEGORY_AD,
    CATEGORY_CHECK,
    CATEGORY_NORMAL,
    CATEGORY_PERSONAL,
    CATEGORY_REPLY,
    CATEGORY_WORK,
    SUBTYPE_AMBIGUOUS,
    SUBTYPE_ATTACHMENT,
    SUBTYPE_INFO,
    SUBTYPE_REPLY,
    SUBTYPE_SCHEDULE,
    ClassificationResult,
    MailMessage,
)
from .rules import Rules, load_default_rules


def _hits(text: str, patterns: tuple[str, ...]) -> list[str]:
    return [pattern for pattern in patterns if pattern in text]


def _any(text: str, patterns: tuple[str, ...]) -> bool:
    return any(pattern in text for pattern in patterns)


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]


def _ambiguous_info_request(
    text: str,
    rules: Rules,
    has_info: bool,
    request_signal: bool,
    has_reply: bool,
    strong_request: bool,
) -> bool:
    if not (has_info and (request_signal or has_reply or strong_request)):
        return False
    request_patterns = set(rules.request) | set(rules.reply) | set(rules.strong_request)
    sentences = _sentences(text)
    for index, sentence in enumerate(sentences):
        if not any(pattern in sentence for pattern in rules.info):
            continue
        for other_index, other in enumerate(sentences):
            if other_index == index:
                continue
            if any(pattern in other for pattern in request_patterns):
                return True
    return False


def _append_reason(parts: list[str], sentence: str) -> None:
    if sentence not in parts:
        parts.append(sentence)


def _notice_result(
    message: MailMessage,
    account: AccountSettings,
    category: str,
    subtype: str,
    action: str,
    reason: str,
    *,
    confidence: float,
    attachment_required: bool = False,
    attachment_flag: str = "",
    high_risk_reasons: tuple[str, ...] = (),
    ambiguity: bool = False,
    alert_schedule: str = ALERT_NONE,
) -> ClassificationResult:
    allowed = extract_email(message.sender) in account.allowed_senders
    if alert_schedule == ALERT_NONE:
        if category in {CATEGORY_PERSONAL, CATEGORY_AD}:
            alert_schedule = ALERT_NONE
        elif subtype == SUBTYPE_INFO:
            alert_schedule = ALERT_NONE
        elif subtype == SUBTYPE_SCHEDULE:
            alert_schedule = ALERT_NONE
        elif subtype == SUBTYPE_ATTACHMENT and attachment_required:
            alert_schedule = ALERT_NONE
        elif not allowed:
            alert_schedule = ALERT_NONE
        else:
            alert_schedule = ALERT_IMMEDIATE
    return ClassificationResult(
        message_id=message.message_id,
        account=message.account,
        sender=message.sender,
        subject=message.subject,
        category=category,
        reason=reason,
        confidence=round(confidence, 2),
        subtype=subtype,
        action=action,
        high_risk_reasons=high_risk_reasons,
        attachment_required=attachment_required,
        attachment_flag=attachment_flag,
        visibility="none" if category in {CATEGORY_PERSONAL, CATEGORY_AD} else "notify",
        ambiguity=ambiguity,
        alert_schedule=alert_schedule,
    )


def classify(
    message: MailMessage,
    account: AccountSettings,
    rules: Rules | None = None,
) -> ClassificationResult:
    rules = rules or load_default_rules()
    result = _classify_by_words(message, account, rules)
    if not message.auto_sent or result.category not in {CATEGORY_REPLY, CATEGORY_WORK}:
        return result
    text = f"{message.subject or ''}\n{message.body_text or ''}\n{message.html_text or ''}".lower()
    if _any(text, rules.security_action_notice):
        return result
    return replace(
        result,
        category=CATEGORY_CHECK,
        subtype=SUBTYPE_ATTACHMENT if result.attachment_required else SUBTYPE_INFO,
        action=ACTION_INFO,
        reason="자동 발송 메일이라 답장·작업 대신 확인만 하면 돼요.",
        confidence=rules.confidence_base,
        alert_schedule=ALERT_NONE,
    )


def _classify_by_words(
    message: MailMessage,
    account: AccountSettings,
    rules: Rules,
) -> ClassificationResult:
    subject = (message.subject or "").lower()
    body = (message.body_text or "").lower()
    text = f"{subject}\n{body}"
    sender = extract_email(message.sender)
    allowed = sender in account.allowed_senders

    personal_hits = _hits(text, rules.personal)
    content = analyze_content(text, rules, subject=message.subject or "")
    unsubscribe = rules.any(text, rules.unsubscribe_terms)
    business_action = _any(
        text,
        rules.request + rules.work + rules.quote + rules.legal + rules.complaint + rules.high_value,
    )

    if (
        (unsubscribe and len(content.ad_hits) >= rules.ad_unsubscribe_min_hits)
        or (len(content.ad_hits) >= rules.ad_no_business_min_hits and not business_action)
    ) and not content.ad_inquiry:
        return ClassificationResult(
            message_id=message.message_id,
            account=message.account,
            sender=message.sender,
            subject=message.subject,
            category=CATEGORY_AD,
            reason="광고성·스팸 신호가 여러 개 보여 알림과 결과에서 제외했어요.",
            confidence=rules.confidence_ad,
            visibility="none",
            alert_schedule=ALERT_NOTIFY_6AM,
        )

    if personal_hits and not business_action and not _any(text, rules.info + rules.work + rules.quote + rules.legal + rules.complaint):
        return ClassificationResult(
            message_id=message.message_id,
            account=message.account,
            sender=message.sender,
            subject=message.subject,
            category=CATEGORY_PERSONAL,
            reason="개인적 인사·약속 중심으로 보여 일반(미처리)로 두었어요. 업무 신호가 없어 알림과 결과에서 제외했어요.",
            confidence=rules.confidence_personal,
            visibility="none",
        )

    has_work = bool(_hits(text, rules.work))
    has_request = bool(_hits(text, rules.request))
    has_reply = bool(_hits(text, rules.reply))
    has_info = bool(_hits(text, rules.info))
    has_quote = bool(_hits(text, rules.quote))
    has_legal = bool(_hits(text, rules.legal))
    has_complaint = bool(_hits(text, rules.complaint))
    has_attachment = bool(message.attachments) and (
        bool(_hits(text, rules.attachment))
        or any(not item.filename for item in message.attachments)
    )
    missing_attachment = bool(_hits(text, rules.attachment_reference)) and not message.attachments
    attachment_need = has_attachment or missing_attachment
    has_schedule = _any(text, rules.schedule)
    has_new_value = bool(_hits(text, rules.high_value))
    strong_request = bool(_hits(text, rules.strong_request))
    request_signal = has_request and not rules.any(text, rules.ambiguous_exclusions)
    ambiguous = _ambiguous_info_request(
        text, rules, has_info, request_signal, has_reply, strong_request
    )
    action_required = _any(text, rules.action_required)
    listing_notice = _any(text, rules.listing_notice)
    media_share = _any(text, rules.media_share) and not _any(text, rules.media_share_exclusions)
    system_notice = _any(text, rules.system_notice)
    soft_quote = _any(text, rules.quote_soft) and _any(
        text, ("어떻게", "문의", "들어가야", "보일", "알려주")
    )
    if soft_quote:
        has_quote = False

    discount_only = bool(content.promotional_term_hits) and not content.price_list_hits
    cold_only = (
        bool(content.cold_outreach_hits)
        and not content.price_list_hits
        and not content.follow_up_hits
    )
    sender_local = sender.split("@", 1)[0]
    noreply_sender = any(
        token in sender_local for token in ("noreply", "no-reply", "donotreply")
    )
    ad_reason = (
        " 광고 관련 단어와 업무 문의가 함께 있어 광고로 분류하지 않고 업무 문의로 봤어요."
        if content.ad_inquiry
        else ""
    )

    if content.phishing_hits and not content.price_list_hits and not content.follow_up_hits:
        return _notice_result(
            message,
            account,
            CATEGORY_AD,
            "",
            ACTION_NONE,
            "사기·계정 위협 신호가 보여 알림과 결과에서 제외했어요.",
            confidence=rules.confidence_ad,
        )

    if discount_only or cold_only:
        return _notice_result(
            message,
            account,
            CATEGORY_AD,
            "",
            ACTION_NONE,
            "광고성·스팸 신호가 여러 개 보여 알림과 결과에서 제외했어요.",
            confidence=rules.confidence_ad,
        )

    if content.newsletter_hits and not (
        content.inquiry_hits or strong_request or action_required or has_work
    ) and not content.price_list_hits:
        return _notice_result(
            message,
            account,
            CATEGORY_AD,
            "",
            ACTION_NONE,
            "뉴스레터·콘텐츠 홍보로 보여 알림과 결과에서 제외했어요.",
            confidence=rules.confidence_ad,
        )

    if (
        content.noncritical_auto_hits
        and noreply_sender
        and not action_required
        and not content.security_action_hits
        and not content.receipt_hits
        and not content.calendar_hits
        and not content.result_hits
    ):
        return _notice_result(
            message,
            account,
            CATEGORY_AD,
            "",
            ACTION_NONE,
            "비치명적 자동 공지로 보여 알림과 결과에서 제외했어요.",
            confidence=rules.confidence_ad,
        )

    if content.security_action_hits and not content.receipt_hits and not content.calendar_hits and not content.security_code_hits:
        subtype = SUBTYPE_ATTACHMENT if attachment_need else SUBTYPE_REPLY
        return _notice_result(
            message,
            account,
            CATEGORY_WORK,
            subtype,
            ACTION_WORK,
            "보안 조치·설정 변경이 필요해 작업 필요로 분류했어요. 첨부 확인 전에는 초안을 만들지 않아요."
            if attachment_need
            else "보안 조치·설정 변경이 필요해 작업 필요로 분류했어요.",
            confidence=0.72,
            attachment_required=attachment_need,
            attachment_flag="확인 필요 · 첨부 확인 필요" if attachment_need else "",
        )

    if (
        content.receipt_hits
        and not action_required
        and not content.security_action_hits
        and not content.calendar_hits
        and not content.result_hits
    ):
        return _notice_result(
            message,
            account,
            CATEGORY_CHECK,
            SUBTYPE_INFO,
            ACTION_INFO,
            "결제·영수증·발급·예약 완료 안내로 보여 확인만 하면 돼요.",
            confidence=rules.confidence_base,
        )

    if (
        content.security_code_hits or content.security_alert_hits
    ) and not content.security_action_hits and not action_required:
        return _notice_result(
            message,
            account,
            CATEGORY_CHECK,
            SUBTYPE_INFO,
            ACTION_INFO,
            "인증·로그인·보안 안내로 보여 확인만 하면 돼요.",
            confidence=rules.confidence_base,
        )

    if content.calendar_hits and not action_required and not content.security_action_hits:
        return _notice_result(
            message,
            account,
            CATEGORY_CHECK,
            SUBTYPE_INFO,
            ACTION_INFO,
            "일정 초대·업데이트 안내로 보여 확인만 하면 돼요.",
            confidence=rules.confidence_base,
        )

    if (
        content.result_hits
        and not action_required
        and not content.security_action_hits
        and not content.receipt_hits
    ):
        return _notice_result(
            message,
            account,
            CATEGORY_CHECK,
            SUBTYPE_INFO,
            ACTION_INFO,
            "결과·진행 경과 안내로 보여 확인만 하면 돼요.",
            confidence=rules.confidence_base,
        )

    if (
        content.noncritical_auto_hits
        and not noreply_sender
        and not action_required
        and not content.security_action_hits
        and not content.receipt_hits
        and not content.calendar_hits
        and not content.result_hits
    ):
        return _notice_result(
            message,
            account,
            CATEGORY_NORMAL,
            SUBTYPE_INFO,
            ACTION_INFO,
            "비치명적 자동 공지로 보여 보통으로 두었어요.",
            confidence=rules.confidence_base,
        )

    if (
        content.service_hits
        and not action_required
        and not content.security_action_hits
        and not content.receipt_hits
        and not content.calendar_hits
        and not content.result_hits
    ):
        return _notice_result(
            message,
            account,
            CATEGORY_CHECK,
            SUBTYPE_INFO,
            ACTION_INFO,
            "서비스·정책 안내로 보여 확인만 하면 돼요.",
            confidence=rules.confidence_base,
        )

    if content.buying_search_hits and not content.listing_request_hits and not action_required:
        return _notice_result(
            message,
            account,
            CATEGORY_CHECK,
            SUBTYPE_INFO,
            ACTION_INFO,
            "매수·매물 탐색 공지로 보여 확인 알림만 하면 돼요.",
            confidence=rules.confidence_base,
        )

    if content.client_request_hits and not action_required:
        subtype = SUBTYPE_ATTACHMENT if attachment_need else SUBTYPE_REPLY
        return _notice_result(
            message,
            account,
            CATEGORY_REPLY,
            subtype,
            ACTION_REPLY,
            "고객에게 전달·회신을 요청하는 업무로 보여 답장 필요로 분류했어요."
            + (" 첨부 확인 전에는 초안을 만들지 않아요." if attachment_need else "")
            + ad_reason,
            confidence=0.7,
            attachment_required=attachment_need,
            attachment_flag="확인 필요 · 첨부 확인 필요" if attachment_need else "",
        )

    if content.status_inquiry_hits and not action_required and not content.client_request_hits:
        return _notice_result(
            message,
            account,
            CATEGORY_REPLY,
            SUBTYPE_REPLY,
            ACTION_REPLY,
            "진행 상황·방법을 확인하는 문의로 보여 답장 필요로 분류했어요." + ad_reason,
            confidence=0.7,
        )

    if action_required and not attachment_need and not content.client_request_hits and not content.status_inquiry_hits:
        return _notice_result(
            message,
            account,
            CATEGORY_WORK,
            SUBTYPE_REPLY,
            ACTION_WORK,
            "직접 제출·등록·입금 등 행동이 필요해 작업 필요로 분류했어요." + ad_reason,
            confidence=0.72,
        )

    if attachment_need:
        if media_share and not (has_work or action_required) and not listing_notice:
            block_reasons = ["정보 공유는 확인만"]
            if not allowed:
                block_reasons.append("허용 수신자 목록에 없음")
            return ClassificationResult(
                message_id=message.message_id,
                account=message.account,
                sender=message.sender,
                subject=message.subject,
                category=CATEGORY_CHECK,
                reason="사진·자료 단순 전달로 보여 확인만 하면 돼요.",
                confidence=rules.confidence_base,
                subtype=SUBTYPE_INFO,
                action=ACTION_INFO,
                high_risk_reasons=(),
                attachment_required=False,
                attachment_flag="",
                visibility="notify",
                ambiguity=False,
            )
        if listing_notice:
            category = CATEGORY_CHECK
            subtype = SUBTYPE_ATTACHMENT
            action = ACTION_INFO
        elif ambiguous and not action_required:
            block_reasons = ["애매한 확인 필요", "첨부 내용 확인 필요"]
            if not allowed:
                block_reasons.append("허용 수신자 목록에 없음")
            return ClassificationResult(
                message_id=message.message_id,
                account=message.account,
                sender=message.sender,
                subject=message.subject,
                category=CATEGORY_CHECK,
                reason="정보 공유와 요청 신호가 섞여 애매하고, 첨부도 있어 확인 전에는 분류·알림만 해요.",
                confidence=rules.confidence_ambiguous,
                subtype=SUBTYPE_AMBIGUOUS,
                action=ACTION_NONE,
                high_risk_reasons=("첨부 필요", "애매한 확인 필요"),
                attachment_required=True,
                attachment_flag="확인 필요 · 첨부 확인 필요",
                visibility="notify",
                ambiguity=True,
            )
        elif has_work or action_required:
            category = CATEGORY_WORK
            subtype = SUBTYPE_ATTACHMENT
            action = ACTION_WORK
        else:
            category = CATEGORY_CHECK
            subtype = SUBTYPE_ATTACHMENT
            action = ACTION_INFO

        high_risk_reasons = ["첨부 필요"]
        if has_quote:
            high_risk_reasons.append("견적·가격")
        if has_legal:
            high_risk_reasons.append("계약·법적 판단")
        if has_complaint:
            high_risk_reasons.append("민원")
        if has_new_value:
            high_risk_reasons.append("신규 고액 거래처")

        block_reasons = ["첨부 내용 확인 필요"]
        for reason in high_risk_reasons:
            block_reasons.append(f"{reason}은 고위험")
        if not allowed:
            block_reasons.append("허용 수신자 목록에 없음")

        confidence = rules.confidence_base + (rules.confidence_work if category == CATEGORY_WORK else 0.0)
        confidence = max(rules.confidence_min, min(rules.confidence_max, confidence))

        reason_parts = ["첨부에 의존하는 요청으로 보여 확인 전에는 초안을 만들지 않았어요."]
        if category == CATEGORY_WORK:
            reason_parts.append("작업 착수 신호가 있어 작업 필요로 두되 첨부 확인 전에는 초안을 만들지 않았어요.")
        if listing_notice:
            reason_parts.append("매물 출회·안내로 보여 답장 없이 확인만 하면 돼요.")
        if content.ad_inquiry:
            reason_parts.append("광고 관련 단어와 업무 문의가 함께 있어 광고로 분류하지 않고 업무 문의로 봤어요.")

        return ClassificationResult(
            message_id=message.message_id,
            account=message.account,
            sender=message.sender,
            subject=message.subject,
            category=category,
            reason=" ".join(reason_parts),
            confidence=round(confidence, 2),
            subtype=subtype,
            action=action,
            high_risk_reasons=tuple(high_risk_reasons),
            attachment_required=True,
            attachment_flag="확인 필요 · 첨부 확인 필요",
            visibility="none" if category in {CATEGORY_PERSONAL, CATEGORY_AD} else "notify",
            ambiguity=False,
        )

    high_risk_reasons: list[str] = []
    if has_quote:
        high_risk_reasons.append("견적·가격")
    if has_legal:
        high_risk_reasons.append("계약·법적 판단")
    if has_complaint:
        high_risk_reasons.append("민원")
    if has_new_value:
        high_risk_reasons.append("신규 고액 거래처")

    forced_simple = False

    if listing_notice and not (has_work or action_required):
        forced_simple = True
        category = CATEGORY_CHECK
        subtype = SUBTYPE_INFO
        action = ACTION_INFO
        high_risk_reasons = ["매물 출회·안내"] + high_risk_reasons
    elif media_share and not (has_work or action_required) and not (
        has_quote or has_legal or has_complaint or has_new_value
    ):
        forced_simple = True
        category = CATEGORY_CHECK
        subtype = SUBTYPE_INFO
        action = ACTION_INFO
        high_risk_reasons = []
    elif system_notice and not (request_signal or has_reply or strong_request) and not (
        has_work or action_required
    ) and not (has_quote or has_legal or has_complaint or has_new_value):
        forced_simple = True
        category = CATEGORY_NORMAL
        subtype = SUBTYPE_INFO
        action = ACTION_INFO
        high_risk_reasons = []

    if forced_simple:
        pass
    elif high_risk_reasons:
        if has_work:
            category = CATEGORY_WORK
            subtype = SUBTYPE_REPLY if (request_signal or has_reply or strong_request) else SUBTYPE_INFO
            action = ACTION_WORK
        elif request_signal or has_reply or strong_request:
            category = CATEGORY_REPLY
            subtype = SUBTYPE_REPLY
            action = ACTION_REPLY
        else:
            category = CATEGORY_CHECK
            subtype = SUBTYPE_INFO if has_info else SUBTYPE_REPLY
            action = ACTION_INFO if has_info else ACTION_REPLY
    elif ambiguous:
        category = CATEGORY_CHECK
        subtype = SUBTYPE_AMBIGUOUS
        action = ACTION_NONE
        high_risk_reasons.append("애매한 확인 필요")
    elif has_work:
        category = CATEGORY_WORK
        subtype = SUBTYPE_REPLY if (request_signal or has_reply or strong_request) else SUBTYPE_INFO
        action = ACTION_WORK
    elif has_schedule and (request_signal or has_reply or strong_request):
        category = CATEGORY_REPLY
        subtype = SUBTYPE_SCHEDULE
        action = ACTION_REPLY
    elif request_signal or has_reply or strong_request:
        category = CATEGORY_REPLY
        subtype = SUBTYPE_REPLY
        action = ACTION_REPLY
    elif has_info:
        category = CATEGORY_CHECK
        subtype = SUBTYPE_INFO
        action = ACTION_INFO
    else:
        category = CATEGORY_NORMAL
        subtype = ""
        action = ACTION_NONE

    if category == CATEGORY_NORMAL and not subtype and not _any(text, rules.business_noise):
        category = CATEGORY_CHECK
        subtype = SUBTYPE_AMBIGUOUS
        action = ACTION_NONE
        high_risk_reasons.append("애매한 확인 필요")

    block_reasons: list[str] = []
    if category in {CATEGORY_PERSONAL, CATEGORY_AD}:
        block_reasons.append("초안 대상 아님")
    elif category == CATEGORY_NORMAL:
        block_reasons.append("보통 메일은 분류·알림만")
    elif subtype == SUBTYPE_INFO:
        block_reasons.append("정보 공유는 확인만")
    elif subtype == SUBTYPE_SCHEDULE:
        block_reasons.append("일정 확인은 초안 없음")
    elif subtype == SUBTYPE_AMBIGUOUS:
        block_reasons.append("애매한 확인 필요")
    elif subtype == SUBTYPE_ATTACHMENT:
        block_reasons.append("첨부 내용 확인 필요")
    elif not allowed:
        block_reasons.append("허용 수신자 목록에 없음")
    for reason in high_risk_reasons:
        if reason not in block_reasons:
            block_reasons.append(f"{reason}은 고위험")

    # 알림 시점 판정: 3단계
    # 1) 즉시 알림: 허용 발신자 + 요청·작업 신호, 또는 서비스다운
    # 2) 오전 7시 리스트업: 매물 등록·물권 정보 전달
    # 3) 오전 6시 알림: 광고성, 서비스 감시실패
    # 그 외: 알림 없음
    if listing_notice and not (has_work or action_required):
        alert_schedule = ALERT_LISTUP_7AM
    elif category == CATEGORY_AD:
        alert_schedule = ALERT_NOTIFY_6AM
    elif (allowed and (request_signal or has_reply or strong_request)) or category in {CATEGORY_REPLY, CATEGORY_WORK}:
        alert_schedule = ALERT_IMMEDIATE
    elif content.service_hits and not action_required:
        # 서비스·정책 안내 중 요청 신호가 없는 건 오전 6시 알림
        alert_schedule = ALERT_NOTIFY_6AM
    else:
        alert_schedule = ALERT_NONE

    if subtype == SUBTYPE_AMBIGUOUS and "애매한 확인 필요" not in high_risk_reasons:
        high_risk_reasons.append("애매한 확인 필요")

    confidence = rules.confidence_base
    if strong_request:
        confidence += rules.confidence_strong_request
    if has_work:
        confidence += rules.confidence_work
    if ambiguous:
        confidence = rules.confidence_ambiguous
    if category == CATEGORY_PERSONAL:
        confidence = rules.confidence_personal
    if category == CATEGORY_AD:
        confidence = rules.confidence_ad
    confidence = max(rules.confidence_min, min(rules.confidence_max, confidence))

    reason_parts: list[str] = []
    if category == CATEGORY_PERSONAL:
        reason_parts.append("개인적 인사·약속 중심으로 보여 일반(미처리)로 두었어요.")
    elif category == CATEGORY_AD:
        reason_parts.append("광고성·스팸 신호가 여러 개 보여 알림과 결과에서 제외했어요.")
    elif category == CATEGORY_CHECK and subtype == SUBTYPE_ATTACHMENT:
        reason_parts.append("첨부에 의존하는 요청으로 보여 확인 전에는 초안을 만들지 않았어요.")
    elif category == CATEGORY_CHECK and subtype == SUBTYPE_AMBIGUOUS:
        reason_parts.append("정보 공유와 요청 신호가 섞여 있어 애매한 확인 필요로 두었어요.")
    elif category == CATEGORY_WORK:
        reason_parts.append("홈페이지·제작·리뉴얼 같은 작업 시작 신호가 보여 작업 필요로 분류했어요.")
    elif category == CATEGORY_REPLY and subtype == SUBTYPE_SCHEDULE:
        reason_parts.append("일정 확인 요청이라 확인만 하고 초안은 만들지 않았어요.")
    elif category == CATEGORY_REPLY:
        reason_parts.append("질문·회신·일정 확인처럼 답장이 필요한 요청이 보여 답장 필요로 분류했어요.")
    elif category == CATEGORY_CHECK and subtype == SUBTYPE_INFO:
        reason_parts.append("자료·현황 공유 중심의 정보 공유 메일로 보여 확인만 하면 돼요.")
    else:
        reason_parts.append("업무 관련 안내·알림이지만 요청·확인·작업 신호는 없어 보통으로 분류했어요.")

    if content.ad_inquiry:
        reason_parts.append("광고 관련 단어와 업무 문의가 함께 있어 광고로 분류하지 않고 업무 문의로 봤어요.")

    if high_risk_reasons and category in {CATEGORY_WORK, CATEGORY_REPLY}:
        reason_parts.append("고위험 유형이 있어 분류·알림만 해요.")

    return ClassificationResult(
        message_id=message.message_id,
        account=message.account,
        sender=message.sender,
        subject=message.subject,
        category=category,
        reason=" ".join(reason_parts),
        confidence=round(confidence, 2),
        subtype=subtype,
        action=action,
        high_risk_reasons=tuple(high_risk_reasons),
        attachment_required=has_attachment,
        attachment_flag="확인 필요 · 첨부 확인 필요" if has_attachment else "",
        visibility="none" if category in {CATEGORY_PERSONAL, CATEGORY_AD} else "notify",
        ambiguity=subtype == SUBTYPE_AMBIGUOUS,
        alert_schedule=alert_schedule,
    )
