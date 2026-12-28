from __future__ import annotations

import re


_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
_RRN_RE = re.compile(r"\b\d{6}-\d{7}\b")
_BRN_RE = re.compile(r"\b\d{3}-\d{2}-\d{5}\b")
_CARD_RE = re.compile(r"\b\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}\b")
_MOBILE_RE = re.compile(r"\b01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}\b")
_DOT_PHONE_RE = re.compile(r"\b010[.](\d{3,4})[.](\d{4})\b")
_SEOL_LANDLINE_RE = re.compile(r"\b02[-.\s]?\d{3,4}[-.\s]?\d{4}\b")
_OTHER_LANDLINE_RE = re.compile(r"\b0\d{1,2}[-.\s]?\d{3,4}[-.\s]?\d{4}\b")
_LONG_DIGIT_RE = re.compile(r"\b\d{12,}\b")
_TOKEN_RE = re.compile(r"\b[A-Za-z0-9_-]{24,}\b")


def mask_text(value: str) -> str:
    if not value:
        return ""
    text = _RRN_RE.sub("******-*******", value)
    text = _BRN_RE.sub("***-**-*****", text)
    text = _CARD_RE.sub("****-****-****-****", text)
    text = _EMAIL_RE.sub(lambda match: f"***@{match.group(1)}", text)
    text = _MOBILE_RE.sub("010-****-****", text)
    text = _DOT_PHONE_RE.sub("010-****-****", text)
    text = _SEOL_LANDLINE_RE.sub("02-****-****", text)
    text = _OTHER_LANDLINE_RE.sub("0**-****-****", text)
    text = _LONG_DIGIT_RE.sub("************", text)
    text = _TOKEN_RE.sub("********", text)
    return text