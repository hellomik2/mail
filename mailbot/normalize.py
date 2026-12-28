from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime, timezone
from email import message_from_bytes, message_from_string, policy
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import quote

from .model import AttachmentInfo, MailMessage


_TEXT_TYPES = {"text/plain", "text/html"}


def _extension(filename: str) -> str:
    return Path(filename).suffix.lower()


def _decode_bytes(data: bytes, charset: Optional[str]) -> str:
    encoding = (charset or "utf-8")
    try:
        return data.decode(encoding, errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() in {"script", "style"}:
            self._skip += 1
        elif tag.lower() in {"br", "p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style"} and self._skip:
            self._skip -= 1
        elif tag.lower() in {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}:
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self._parts.append(data)

    def text(self) -> str:
        return re.sub(r"\n{3,}", "\n\n", "".join(self._parts))


_MAX_HTML_LENGTH = 16666  # "<a " * 16666 ≈ 2초 이내 처리 기준선


def html_to_text(html: str) -> str:
    if len(html) > _MAX_HTML_LENGTH:
        return ""
    parser = _HTMLTextExtractor()
    parser.feed(html or "")
    parser.close()
    return parser.text()


def _clean(value: Optional[str]) -> str:
    return re.sub(r"\s+", " ", (value or "")).strip()


def _addresses(value: Optional[str]) -> tuple[str, ...]:
    if not value:
        return ()
    value = str(value)
    addresses: list[str] = []
    for _name, address in getaddresses([value]):
        if address:
            addresses.append(address.strip().lower())
    return tuple(addresses)


def _sender(value: Optional[str]) -> str:
    addresses = _addresses(value)
    return addresses[0] if addresses else ""


_AUTO_SENDER_TOKENS = ("noreply", "donotreply", "notification", "notify", "mailer")


def _is_auto_sent(headers, sender: str) -> bool:
    """수신거부·목록·대량·자동 발송 꼬리표나 noreply류 주소로 사람이 쓰지 않은 메일을 가린다."""
    if headers.get("list-unsubscribe") or headers.get("list-id"):
        return True
    if str(headers.get("precedence") or "").strip().lower() in {"bulk", "list", "junk"}:
        return True
    if str(headers.get("auto-submitted") or "no").strip().lower() != "no":
        return True
    local = re.sub(r"[-_.]", "", sender.split("@", 1)[0].lower())
    return any(token in local for token in _AUTO_SENDER_TOKENS)


def _timestamp(value: Optional[str], fallback: Optional[datetime] = None) -> Optional[datetime]:
    if not value:
        return fallback
    try:
        parsed = parsedate_to_datetime(str(value))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (TypeError, ValueError):
        return fallback


def _from_email_part(part, body_text: list[str], html_text: list[str], attachments: list[AttachmentInfo]) -> None:
    content_type = part.get_content_type()
    filename = part.get_filename()

    if filename:
        attachments.append(AttachmentInfo(filename, _extension(filename), content_type))
        return

    if content_type not in _TEXT_TYPES:
        return

    payload = part.get_payload(decode=True)
    if not payload:
        return
    charset = part.get_content_charset() or "utf-8"
    text = _decode_bytes(payload, charset)
    if content_type == "text/plain":
        body_text.append(text)
    else:
        html_text.append(text)


def _parse_email(raw):
    if isinstance(raw, bytes):
        return message_from_bytes(raw, policy=policy.default)
    if isinstance(raw, str):
        return message_from_bytes(raw.encode("utf-8"), policy=policy.default)
    return raw


def _masked_attachment_count(message) -> int:
    raw = str(message.get("X-Masked-Original-Attachment-Count") or "")
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def normalize_email_message(
    raw,
    account: str,
    account_type: str,
    message_id_override: Optional[str] = None,
) -> MailMessage:
    message = _parse_email(raw)

    if message_id_override:
        message_id = message_id_override
    else:
        message_id = str(message.get("Message-ID") or "").strip()
        if not message_id:
            digest = hashlib.sha256(repr(raw).encode("utf-8")).hexdigest()[:24]
            message_id = f"<{account}:{digest}>"

    body_text: list[str] = []
    html_text: list[str] = []
    attachments: list[AttachmentInfo] = []
    for part in message.walk():
        if part.is_multipart():
            continue
        _from_email_part(part, body_text, html_text, attachments)

    plain = "\n".join(body_text).strip()
    html = "\n".join(html_text).strip()
    masked_count = _masked_attachment_count(message)
    if masked_count > 0 and not attachments:
        attachments.append(AttachmentInfo("", "", "", count=masked_count))
    if not plain and html:
        plain = html_to_text(html)

    recipients = _addresses(str(message.get("To") or "")) + _addresses(str(message.get("Cc") or ""))
    received_at = _timestamp(str(message.get("Date") or ""))

    return MailMessage(
        message_id=message_id,
        account=account,
        account_type=account_type,
        sender=_sender(str(message.get("From") or "")),
        subject=_clean(str(message.get("Subject") or ""))[:500],
        body_text=plain,
        html_text=html,
        attachments=tuple(attachments),
        recipients=recipients,
        received_at=received_at,
        labels=(),
        auto_sent=_is_auto_sent(message, _sender(str(message.get("From") or ""))),
    )


def _collect_gmail_headers(part: dict, headers: dict[str, str]) -> None:
    for header in part.get("headers", []):
        name = str(header.get("name", "")).lower()
        value = str(header.get("value", ""))
        if name and name not in headers:
            headers[name] = value


def _walk_gmail_part(
    part: dict,
    body_text: list[str],
    html_text: list[str],
    attachments: list[AttachmentInfo],
) -> None:
    content_type = str(part.get("mimeType", "")).lower()
    filename = str(part.get("filename", ""))

    if filename:
        attachments.append(AttachmentInfo(filename, _extension(filename), content_type))
        return

    if content_type in _TEXT_TYPES:
        data = part.get("body", {}).get("data")
        if data:
            try:
                payload = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
            except Exception:
                payload = b""
            if payload:
                text = _decode_bytes(payload, "utf-8")
                if content_type == "text/plain":
                    body_text.append(text)
                else:
                    html_text.append(text)

    for child in part.get("parts", []):
        if isinstance(child, dict):
            _walk_gmail_part(child, body_text, html_text, attachments)


def normalize_gmail_message(gmail_message: dict, account: str) -> MailMessage:
    payload = gmail_message.get("payload") or {}
    headers: dict[str, str] = {}
    _collect_gmail_headers(payload, headers)

    body_text: list[str] = []
    html_text: list[str] = []
    attachments: list[AttachmentInfo] = []
    _walk_gmail_part(payload, body_text, html_text, attachments)

    plain = "\n".join(body_text).strip()
    html = "\n".join(html_text).strip()
    if not plain and html:
        plain = html_to_text(html)

    internal_date = gmail_message.get("internalDate")
    received_at = None
    if internal_date:
        try:
            received_at = datetime.fromtimestamp(int(internal_date) / 1000, tz=timezone.utc)
        except (TypeError, ValueError, OverflowError):
            received_at = None
    if received_at is None:
        received_at = _timestamp(headers.get("date"))

    message_id = headers.get("message-id") or str(gmail_message.get("id") or "")

    return MailMessage(
        message_id=message_id,
        account=account,
        account_type="gmail",
        sender=_sender(headers.get("from")),
        subject=_clean(headers.get("subject"))[:500],
        body_text=plain,
        html_text=html,
        attachments=tuple(attachments),
        recipients=_addresses(headers.get("to")) + _addresses(headers.get("cc")),
        received_at=received_at,
        labels=tuple(str(x) for x in gmail_message.get("labelIds", [])),
        auto_sent=_is_auto_sent(headers, _sender(headers.get("from"))),
        provider_id=str(gmail_message.get("id") or ""),
    )
