from __future__ import annotations

import re
from dataclasses import dataclass

from .rules import Rules


_PROMOTIONAL_IMPERATIVES = (
    "문의하세요",
    "문의 부탁",
    "연락 주세요",
    "연락주세요",
    "신청하세요",
    "참여하세요",
    "지금 바로",
    "확인해 보세요",
    "확인하시기",
    "클릭",
    "다운로드",
    "가입하세요",
    "신청하기",
    "참여하기",
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


@dataclass(frozen=True)
class ContentSignals:
    ad_hits: tuple[str, ...]
    business_hits: tuple[str, ...]
    ad_inquiry: bool
    business_intent: bool
    promotional: bool
    mixed: bool
    inquiry_hits: tuple[str, ...] = ()
    promotional_term_hits: tuple[str, ...] = ()
    promotional_cta_hits: tuple[str, ...] = ()
    price_list_hits: tuple[str, ...] = ()
    cold_outreach_hits: tuple[str, ...] = ()
    follow_up_hits: tuple[str, ...] = ()
    newsletter_hits: tuple[str, ...] = ()
    security_code_hits: tuple[str, ...] = ()
    security_action_hits: tuple[str, ...] = ()
    security_alert_hits: tuple[str, ...] = ()
    receipt_hits: tuple[str, ...] = ()
    calendar_hits: tuple[str, ...] = ()
    result_hits: tuple[str, ...] = ()
    service_hits: tuple[str, ...] = ()
    buying_search_hits: tuple[str, ...] = ()
    client_request_hits: tuple[str, ...] = ()
    status_inquiry_hits: tuple[str, ...] = ()
    listing_request_hits: tuple[str, ...] = ()
    phishing_hits: tuple[str, ...] = ()
    noncritical_auto_hits: tuple[str, ...] = ()


def _hits(text: str, patterns: tuple[str, ...]) -> list[str]:
    return [pattern for pattern in patterns if pattern in text]


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in _SENTENCE_SPLIT.split(text) if part.strip()]


def analyze_content(
    text: str,
    rules: Rules,
    subject: str = "",
) -> ContentSignals:
    """Separate advertising vocabulary from a business inquiry.

    A message is an ad inquiry when an advertising term and a business intent
    appear in the same sentence and that sentence is not a call to action. A
    generic proposal also counts when a separate sentence asks a specific
    question. Cold outreach, discount-only mail, and pure newsletters stay ads
    unless a price list or a follow-up thread makes them a real business item.
    """

    business_patterns = (
        rules.request
        + rules.work
        + rules.quote
        + rules.legal
        + rules.complaint
        + rules.high_value
    )
    ad_hits = tuple(_hits(text, rules.ad))
    business_hits = tuple(_hits(text, business_patterns))
    inquiry_hits = tuple(_hits(text, rules.inquiry_terms))
    promotional_term_hits = tuple(_hits(text, rules.promotional_terms))
    promotional_cta_hits = tuple(_hits(text, rules.promotional_cta))
    price_list_hits = tuple(_hits(text, rules.price_list))
    cold_outreach_hits = tuple(_hits(text, rules.cold_outreach))
    follow_up_hits = tuple(_hits(text, rules.follow_up))
    newsletter_hits = tuple(_hits(text, rules.newsletter))
    security_code_hits = tuple(_hits(text, rules.security_code_notice))
    security_action_hits = tuple(_hits(text, rules.security_action_notice))
    security_alert_hits = tuple(_hits(text, rules.security_alert_notice))
    receipt_hits = tuple(_hits(text, rules.receipt_notice))
    calendar_hits = tuple(_hits(text, rules.calendar_notice))
    result_hits = tuple(_hits(text, rules.result_notice))
    service_hits = tuple(_hits(text, rules.service_notice))
    buying_search_hits = tuple(_hits(text, rules.buying_search_notice))
    client_request_hits = tuple(_hits(text, rules.client_request))
    status_inquiry_hits = tuple(_hits(text, rules.status_inquiry))
    listing_request_hits = tuple(_hits(text, rules.listing_request))
    phishing_hits = tuple(_hits(text, rules.phishing_threat))
    noncritical_auto_hits = tuple(_hits(text, rules.noncritical_auto_notice))

    sentences = _sentences(text)
    ad_inquiry = False
    for sentence in sentences:
        if _hits(sentence, rules.promotional_cta):
            continue
        if _hits(sentence, rules.ad) and _hits(sentence, rules.inquiry_terms):
            ad_inquiry = True
            break

    if not ad_inquiry:
        proposal_sentences = [
            sentence for sentence in sentences
            if _hits(sentence, rules.ad) and "제안" in sentence
        ]
        inquiry_sentences = [
            sentence for sentence in sentences
            if _hits(sentence, rules.inquiry_terms)
            and not _hits(sentence, rules.promotional_cta)
        ]
        if proposal_sentences and inquiry_sentences:
            ad_inquiry = True

    discount_only = bool(promotional_term_hits) and not price_list_hits
    cold_only = bool(cold_outreach_hits) and not price_list_hits and not follow_up_hits
    if discount_only or cold_only:
        ad_inquiry = False

    promotional = bool(ad_hits) and any(
        term in text for term in ("무료", "지금 바로", "선착순", "한정", "쿠폰", "당첨", "즉시")
    ) or bool(promotional_term_hits)
    tagged_promotional = "(광고)" in subject.lower() and promotional
    promotional_unsubscribe = promotional and rules.any(text, rules.unsubscribe_terms)
    if tagged_promotional or promotional_unsubscribe:
        ad_inquiry = False
    mixed = bool(ad_hits) and bool(business_hits) and not ad_inquiry

    return ContentSignals(
        ad_hits=ad_hits,
        business_hits=business_hits,
        ad_inquiry=ad_inquiry,
        business_intent=bool(business_hits),
        promotional=promotional,
        mixed=mixed,
        inquiry_hits=inquiry_hits,
        promotional_term_hits=promotional_term_hits,
        promotional_cta_hits=promotional_cta_hits,
        price_list_hits=price_list_hits,
        cold_outreach_hits=cold_outreach_hits,
        follow_up_hits=follow_up_hits,
        newsletter_hits=newsletter_hits,
        security_code_hits=security_code_hits,
        security_action_hits=security_action_hits,
        security_alert_hits=security_alert_hits,
        receipt_hits=receipt_hits,
        calendar_hits=calendar_hits,
        result_hits=result_hits,
        service_hits=service_hits,
        buying_search_hits=buying_search_hits,
        client_request_hits=client_request_hits,
        status_inquiry_hits=status_inquiry_hits,
        listing_request_hits=listing_request_hits,
        phishing_hits=phishing_hits,
        noncritical_auto_hits=noncritical_auto_hits,
    )