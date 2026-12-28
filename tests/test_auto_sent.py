from __future__ import annotations

import base64
import unittest
from dataclasses import replace
from email.message import EmailMessage

from helpers import make_account, make_message
from mailbot.classify import classify
from mailbot.normalize import normalize_email_message, normalize_gmail_message


WORK_BODY = "서비스 이용을 위해 신청서를 등록해 주세요."


def _raw(*headers: str, sender: str = "client@example.com") -> bytes:
    lines = [
        f"From: {sender}",
        "To: biz@publikgasan.com",
        "Subject: notice",
        "Message-ID: <auto-1@example.com>",
        "Content-Type: text/plain; charset=utf-8",
        *headers,
        "",
        WORK_BODY,
    ]
    return "\r\n".join(lines).encode("utf-8")


class AutoSentHeaderTests(unittest.TestCase):
    def test_eml_headers_mark_auto_sent(self) -> None:
        for header in (
            "List-Unsubscribe: <mailto:u@example.com>",
            "List-Id: <news.example.com>",
            "Precedence: bulk",
            "Auto-Submitted: auto-generated",
        ):
            with self.subTest(header=header):
                self.assertTrue(normalize_email_message(_raw(header), "biz", "naver").auto_sent)

    def test_person_mail_is_not_auto_sent(self) -> None:
        self.assertFalse(normalize_email_message(_raw(), "biz", "naver").auto_sent)
        self.assertFalse(
            normalize_email_message(_raw("Auto-Submitted: no"), "biz", "naver").auto_sent
        )

    def test_noreply_senders_mark_auto_sent(self) -> None:
        for sender in ("no-reply@example.com", "do_not_reply@example.com", "notifications@example.com"):
            with self.subTest(sender=sender):
                self.assertTrue(
                    normalize_email_message(_raw(sender=sender), "biz", "naver").auto_sent
                )

    def test_gmail_headers_mark_auto_sent(self) -> None:
        def gmail(*extra: dict) -> dict:
            headers = [{"name": "From", "value": "client@example.com"}, *extra]
            return {"id": "g1", "payload": {"mimeType": "text/plain", "headers": headers}}

        listed = gmail({"name": "List-Unsubscribe", "value": "<mailto:u@example.com>"})
        self.assertTrue(normalize_gmail_message(listed, "biz").auto_sent)
        self.assertFalse(normalize_gmail_message(gmail(), "biz").auto_sent)


class AutoSentClassificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.account = make_account()

    def test_auto_sent_work_is_lowered_to_check(self) -> None:
        message = make_message("안내", WORK_BODY)
        self.assertEqual(classify(message, self.account).category, "작업 필요")
        result = classify(replace(message, auto_sent=True), self.account)
        self.assertEqual(result.category, "확인 필요")
        self.assertEqual(result.subtype, "정보 공유(확인만)")
        self.assertEqual(result.action, "정보 확인")
        self.assertEqual(result.visibility, "notify")
        self.assertEqual(result.alert_schedule, "none")

    def test_auto_sent_reply_is_lowered_to_check(self) -> None:
        message = make_message("문의", "내용 확인 후 회신 부탁드립니다.")
        self.assertEqual(classify(message, self.account).category, "답장 필요")
        self.assertEqual(
            classify(replace(message, auto_sent=True), self.account).category, "확인 필요"
        )

    def test_auto_sent_security_action_stays_work(self) -> None:
        message = make_message("Notice", "Your API key expires tomorrow.")
        self.assertEqual(classify(message, self.account).category, "작업 필요")
        self.assertEqual(
            classify(replace(message, auto_sent=True), self.account).category, "작업 필요"
        )

    def test_auto_sent_ad_stays_hidden(self) -> None:
        message = make_message("할인", "특가 할인 이벤트 쿠폰 수신거부")
        self.assertEqual(classify(message, self.account).category, "광고성·스팸")
        self.assertEqual(
            classify(replace(message, auto_sent=True), self.account).category, "광고성·스팸"
        )


class AutoSentEndToEndTests(unittest.TestCase):
    HTML = "<p>Your API key expires tomorrow.</p>"
    PLAIN = "내용 확인 후 회신 부탁드립니다."

    def _eml(self, html: str) -> bytes:
        message = EmailMessage()
        message["From"] = "no-reply@example.com"
        message["To"] = "biz@publikgasan.com"
        message["Subject"] = "notice"
        message["Message-ID"] = "<auto-2@example.com>"
        message.set_content(self.PLAIN)
        message.add_alternative(html, subtype="html")
        return message.as_bytes()

    def _gmail(self, html: str) -> dict:
        def part(kind: str, text: str) -> dict:
            data = base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")
            return {"mimeType": kind, "body": {"data": data}}

        return {
            "id": "g2",
            "payload": {
                "mimeType": "multipart/alternative",
                "headers": [{"name": "From", "value": "no-reply@example.com"}],
                "parts": [part("text/plain", self.PLAIN), part("text/html", html)],
            },
        }

    def _categories(self, html: str) -> list[str]:
        account = make_account()
        return [
            classify(normalize_email_message(self._eml(html), "biz", "naver"), account).category,
            classify(normalize_gmail_message(self._gmail(html), "biz"), account).category,
        ]

    def test_auto_sent_mail_is_lowered(self) -> None:
        self.assertEqual(self._categories("<p>안내</p>"), ["확인 필요", "확인 필요"])

    def test_security_action_only_in_html_is_not_lowered(self) -> None:
        self.assertEqual(self._categories(self.HTML), ["답장 필요", "답장 필요"])


if __name__ == "__main__":
    unittest.main()
