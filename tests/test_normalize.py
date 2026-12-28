from __future__ import annotations

import base64
import unittest
from email.message import EmailMessage

from mailbot.normalize import normalize_email_message, normalize_gmail_message


def b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


class NormalizeTests(unittest.TestCase):
    def test_email_extracts_body_and_attachment_metadata_only(self) -> None:
        message = EmailMessage()
        message["From"] = "Client <client@example.com>"
        message["To"] = "biz@publikgasan.com"
        message["Subject"] = "첨부 테스트"
        message["Message-ID"] = "<normalize-1@example.com>"
        message.set_content("본문 내용입니다.")
        message.add_attachment(b"secret attachment body", filename="견적서 1억.pdf", maintype="application", subtype="pdf")
        message.add_attachment(b"plain attachment body", filename="메모.txt", maintype="text", subtype="plain")

        normalized = normalize_email_message(message, "biz", "gmail")

        self.assertIn("본문 내용입니다.", normalized.body_text)
        self.assertNotIn("secret attachment body", normalized.body_text)
        self.assertNotIn("plain attachment body", normalized.body_text)
        self.assertEqual(len(normalized.attachments), 2)
        self.assertEqual(normalized.attachments[0].filename, "견적서 1억.pdf")
        self.assertEqual(normalized.attachments[0].extension, ".pdf")
        self.assertEqual(normalized.attachments[1].filename, "메모.txt")
        self.assertEqual(normalized.attachments[1].extension, ".txt")
        self.assertEqual(normalized.sender, "client@example.com")
        self.assertEqual(normalized.subject, "첨부 테스트")
        self.assertEqual(normalized.message_id, "<normalize-1@example.com>")

    def test_html_fallback_becomes_text(self) -> None:
        raw = (
            "From: client@example.com\n"
            "To: biz@publikgasan.com\n"
            "Subject: HTML 메일\n"
            "Message-ID: <html-1@example.com>\n"
            "Content-Type: text/html; charset=utf-8\n"
            "\n"
            "<html><body><p>HTML body text.</p><script>secret()</script></body></html>"
        )
        normalized = normalize_email_message(raw, "biz", "gmail")
        self.assertIn("HTML body text.", normalized.body_text)
        self.assertNotIn("secret()", normalized.body_text)

    def test_masked_attachment_count_keeps_metadata_without_body(self) -> None:
        message = EmailMessage()
        message["From"] = "client@example.com"
        message["To"] = "biz@publikgasan.com"
        message["Subject"] = "매물표 안내"
        message["Message-ID"] = "<masked-2@example.com>"
        message["X-Masked-Original-Attachment-Count"] = "3"
        message.set_content("본문만 있고 실제 MIME 첨부 부분은 없는 마스킹 사본입니다.")

        normalized = normalize_email_message(message, "biz", "gmail")

        self.assertEqual(len(normalized.attachments), 1)
        self.assertEqual(normalized.attachments[0].count, 3)
        self.assertEqual(normalized.attachments[0].filename, "")
        self.assertNotIn("secret attachment", normalized.body_text)

    def test_zero_masked_attachment_count_adds_no_placeholder(self) -> None:
        message = EmailMessage()
        message["From"] = "client@example.com"
        message["To"] = "biz@publikgasan.com"
        message["Subject"] = "첨부 없음"
        message["Message-ID"] = "<masked-3@example.com>"
        message["X-Masked-Original-Attachment-Count"] = "0"
        message.set_content("본문만 있습니다.")

        normalized = normalize_email_message(message, "biz", "gmail")

        self.assertEqual(normalized.attachments, ())

    def test_gmail_payload_normalizes(self) -> None:
        gmail_message = {
            "id": "gmail-1",
            "labelIds": ["INBOX", "UNREAD"],
            "internalDate": "1700000000000",
            "payload": {
                "mimeType": "multipart/alternative",
                "headers": [
                    {"name": "From", "value": "Client <client@example.com>"},
                    {"name": "To", "value": "biz@publikgasan.com"},
                    {"name": "Subject", "value": "Gmail 테스트"},
                    {"name": "Message-ID", "value": "<gmail-1@example.com>"},
                ],
                "parts": [
                    {"mimeType": "text/plain", "filename": "", "body": {"data": b64url("Gmail 본문")}},
                    {"mimeType": "text/plain", "filename": "note.txt", "body": {"data": b64url("plain note body")}},
                    {"mimeType": "application/pdf", "filename": "견적서.pdf", "body": {"data": b64url("attachment")}},
                    {"mimeType": "text/html", "filename": "", "body": {"data": b64url("<p>HTML 본문</p>")}},
                ],
            },
        }

        normalized = normalize_gmail_message(gmail_message, "biz")

        self.assertIn("Gmail 본문", normalized.body_text)
        self.assertNotIn("attachment", normalized.body_text)
        self.assertNotIn("plain note body", normalized.body_text)
        self.assertEqual(sorted(item.filename for item in normalized.attachments), ["note.txt", "견적서.pdf"])
        self.assertEqual(normalized.account, "biz")
        self.assertEqual(normalized.labels, ("INBOX", "UNREAD"))


if __name__ == "__main__":
    unittest.main()
