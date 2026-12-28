from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any


class RulesError(ValueError):
    pass


@dataclass(frozen=True)
class Rules:
    version: str
    personal: tuple[str, ...]
    request: tuple[str, ...]
    reply: tuple[str, ...]
    info: tuple[str, ...]
    work: tuple[str, ...]
    quote: tuple[str, ...]
    legal: tuple[str, ...]
    complaint: tuple[str, ...]
    attachment: tuple[str, ...]
    attachment_reference: tuple[str, ...]
    high_value: tuple[str, ...]
    ad: tuple[str, ...]
    business_noise: tuple[str, ...]
    strong_request: tuple[str, ...]
    schedule: tuple[str, ...]
    unsubscribe_terms: tuple[str, ...]
    ambiguous_exclusions: tuple[str, ...]
    action_required: tuple[str, ...]
    listing_notice: tuple[str, ...]
    media_share: tuple[str, ...]
    media_share_exclusions: tuple[str, ...]
    system_notice: tuple[str, ...]
    quote_soft: tuple[str, ...]
    promotional_terms: tuple[str, ...]
    promotional_cta: tuple[str, ...]
    inquiry_terms: tuple[str, ...]
    price_list: tuple[str, ...]
    cold_outreach: tuple[str, ...]
    follow_up: tuple[str, ...]
    newsletter: tuple[str, ...]
    security_code_notice: tuple[str, ...]
    security_action_notice: tuple[str, ...]
    security_alert_notice: tuple[str, ...]
    receipt_notice: tuple[str, ...]
    calendar_notice: tuple[str, ...]
    result_notice: tuple[str, ...]
    service_notice: tuple[str, ...]
    buying_search_notice: tuple[str, ...]
    client_request: tuple[str, ...]
    status_inquiry: tuple[str, ...]
    listing_request: tuple[str, ...]
    phishing_threat: tuple[str, ...]
    noncritical_auto_notice: tuple[str, ...]
    ad_unsubscribe_min_hits: int
    ad_no_business_min_hits: int
    confidence_base: float
    confidence_strong_request: float
    confidence_work: float
    confidence_ambiguous: float
    confidence_personal: float
    confidence_ad: float
    confidence_min: float
    confidence_max: float

    def hits(self, text: str, patterns: tuple[str, ...]) -> list[str]:
        return [pattern for pattern in patterns if pattern in text]

    def any(self, text: str, patterns: tuple[str, ...]) -> bool:
        return any(pattern in text for pattern in patterns)


def _require_string_list(value: Any, name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise RulesError(f"{name} must be an array of strings")
    return tuple(item for item in value if item)


def _require_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RulesError(f"{name} must be a number")
    return float(value)


def load_rules(path: str | Path) -> Rules:
    rules_path = Path(path)
    try:
        raw = json.loads(rules_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise RulesError(f"rules file not found: {rules_path}") from exc
    except json.JSONDecodeError as exc:
        raise RulesError(f"rules file is not valid JSON: {exc}") from exc

    patterns = raw.get("patterns")
    if not isinstance(patterns, dict):
        raise RulesError("rules.patterns must be an object")

    required_patterns = (
        "personal",
        "request",
        "reply",
        "info",
        "work",
        "quote",
        "legal",
        "complaint",
        "attachment",
        "attachment_reference",
        "high_value",
        "ad",
        "business_noise",
        "strong_request",
        "schedule",
        "action_required",
        "listing_notice",
        "media_share",
        "media_share_exclusions",
        "system_notice",
        "quote_soft",
        "promotional_terms",
        "promotional_cta",
        "inquiry_terms",
        "price_list",
        "cold_outreach",
        "follow_up",
        "newsletter",
        "security_code_notice",
        "security_action_notice",
        "security_alert_notice",
        "receipt_notice",
        "calendar_notice",
        "result_notice",
        "service_notice",
        "buying_search_notice",
        "client_request",
        "status_inquiry",
        "listing_request",
        "phishing_threat",
        "noncritical_auto_notice",
    )
    missing = [name for name in required_patterns if name not in patterns]
    if missing:
        raise RulesError(f"rules.patterns missing: {', '.join(missing)}")

    ad_rules = raw.get("ad_rules", {})
    confidence = raw.get("confidence", {})
    if not isinstance(ad_rules, dict) or not isinstance(confidence, dict):
        raise RulesError("rules.ad_rules and rules.confidence must be objects")

    unsubscribe_min = _require_number(ad_rules.get("unsubscribe_min_hits"), "ad_rules.unsubscribe_min_hits")
    no_business_min = _require_number(ad_rules.get("no_business_min_hits"), "ad_rules.no_business_min_hits")
    if unsubscribe_min < 1 or no_business_min < 1:
        raise RulesError("ad thresholds must be at least 1")

    base = _require_number(confidence.get("base", 0.55), "confidence.base")
    low = _require_number(confidence.get("min", 0.3), "confidence.min")
    high = _require_number(confidence.get("max", 0.95), "confidence.max")
    if not (0 <= low <= high <= 1):
        raise RulesError("confidence.min/max must be between 0 and 1 with min <= max")

    return Rules(
        version=str(raw.get("version", "0.0.0")),
        personal=_require_string_list(patterns["personal"], "patterns.personal"),
        request=_require_string_list(patterns["request"], "patterns.request"),
        reply=_require_string_list(patterns["reply"], "patterns.reply"),
        info=_require_string_list(patterns["info"], "patterns.info"),
        work=_require_string_list(patterns["work"], "patterns.work"),
        quote=_require_string_list(patterns["quote"], "patterns.quote"),
        legal=_require_string_list(patterns["legal"], "patterns.legal"),
        complaint=_require_string_list(patterns["complaint"], "patterns.complaint"),
        attachment=_require_string_list(patterns["attachment"], "patterns.attachment"),
        attachment_reference=_require_string_list(patterns["attachment_reference"], "patterns.attachment_reference"),
        high_value=_require_string_list(patterns["high_value"], "patterns.high_value"),
        ad=_require_string_list(patterns["ad"], "patterns.ad"),
        business_noise=_require_string_list(patterns["business_noise"], "patterns.business_noise"),
        strong_request=_require_string_list(patterns["strong_request"], "patterns.strong_request"),
        schedule=_require_string_list(patterns["schedule"], "patterns.schedule"),
        unsubscribe_terms=_require_string_list(raw.get("unsubscribe_terms", []), "unsubscribe_terms"),
        ambiguous_exclusions=_require_string_list(raw.get("ambiguous_exclusions", []), "ambiguous_exclusions"),
        action_required=_require_string_list(patterns["action_required"], "patterns.action_required"),
        listing_notice=_require_string_list(patterns["listing_notice"], "patterns.listing_notice"),
        media_share=_require_string_list(patterns["media_share"], "patterns.media_share"),
        media_share_exclusions=_require_string_list(
            patterns["media_share_exclusions"], "patterns.media_share_exclusions"
        ),
        system_notice=_require_string_list(patterns["system_notice"], "patterns.system_notice"),
        quote_soft=_require_string_list(patterns["quote_soft"], "patterns.quote_soft"),
        promotional_terms=_require_string_list(patterns["promotional_terms"], "patterns.promotional_terms"),
        promotional_cta=_require_string_list(patterns["promotional_cta"], "patterns.promotional_cta"),
        inquiry_terms=_require_string_list(patterns["inquiry_terms"], "patterns.inquiry_terms"),
        price_list=_require_string_list(patterns["price_list"], "patterns.price_list"),
        cold_outreach=_require_string_list(patterns["cold_outreach"], "patterns.cold_outreach"),
        follow_up=_require_string_list(patterns["follow_up"], "patterns.follow_up"),
        newsletter=_require_string_list(patterns["newsletter"], "patterns.newsletter"),
        security_code_notice=_require_string_list(patterns["security_code_notice"], "patterns.security_code_notice"),
        security_action_notice=_require_string_list(patterns["security_action_notice"], "patterns.security_action_notice"),
        security_alert_notice=_require_string_list(patterns["security_alert_notice"], "patterns.security_alert_notice"),
        receipt_notice=_require_string_list(patterns["receipt_notice"], "patterns.receipt_notice"),
        calendar_notice=_require_string_list(patterns["calendar_notice"], "patterns.calendar_notice"),
        result_notice=_require_string_list(patterns["result_notice"], "patterns.result_notice"),
        service_notice=_require_string_list(patterns["service_notice"], "patterns.service_notice"),
        buying_search_notice=_require_string_list(patterns["buying_search_notice"], "patterns.buying_search_notice"),
        client_request=_require_string_list(patterns["client_request"], "patterns.client_request"),
        status_inquiry=_require_string_list(patterns["status_inquiry"], "patterns.status_inquiry"),
        listing_request=_require_string_list(patterns["listing_request"], "patterns.listing_request"),
        phishing_threat=_require_string_list(patterns["phishing_threat"], "patterns.phishing_threat"),
        noncritical_auto_notice=_require_string_list(patterns["noncritical_auto_notice"], "patterns.noncritical_auto_notice"),
        ad_unsubscribe_min_hits=int(unsubscribe_min),
        ad_no_business_min_hits=int(no_business_min),
        confidence_base=base,
        confidence_strong_request=_require_number(confidence.get("strong_request", 0.1), "confidence.strong_request"),
        confidence_work=_require_number(confidence.get("work", 0.1), "confidence.work"),
        confidence_ambiguous=_require_number(confidence.get("ambiguous", 0.4), "confidence.ambiguous"),
        confidence_personal=_require_number(confidence.get("personal", 0.8), "confidence.personal"),
        confidence_ad=_require_number(confidence.get("ad", 0.9), "confidence.ad"),
        confidence_min=low,
        confidence_max=high,
    )


@lru_cache(maxsize=4)
def load_default_rules() -> Rules:
    path = Path(__file__).resolve().parents[1] / "config" / "rules.json"
    return load_rules(path)
