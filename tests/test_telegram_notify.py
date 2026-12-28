from __future__ import annotations

import html
import io
import json
import sqlite3
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mailbot.model import ClassificationResult, MailMessage
from mailbot.privacy import mask_text
from mailbot.storage import connect, init_db, init_telegram_tables, init_seen_provider_ids
from mailbot.telegram_notify import (
    AUTH_COOLDOWN_HOURS,
    _build_auth_stopped_text,
    _build_message_text,
    _masked_html,
    _replace_dashboard_link,
    build_notification_events,
    notify_run,
    send_telegram,
    should_send_auth_stopped,
)

HERE = Path(__file__).resolve().parent


class _FakeHttpResponse:
    """urllib 응답처럼 행동하는 테스트용 객체."""

    def __init__(self, body: str, status: int = 200):
        self._body = body.encode("utf-8")
        self.status = status

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class FakeOpener:
    """urllib.request 대체 opener: 테스트용 응답을 반환."""

    def __init__(self, responses: list):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def urlopen(self, request, timeout=None):
        self.calls.append({
            "url": request.full_url,
            "data": request.data,
            "method": request.method,
        })
        resp = self.responses.pop(0)
        if isinstance(resp, Exception):
            raise resp
        if isinstance(resp, _FakeHttpResponse):
            return resp
        # dict 또는 str을 _FakeHttpResponse로 변환
        if isinstance(resp, dict):
            return _FakeHttpResponse(resp.get("body", ""), resp.get("status", 200))
        if isinstance(resp, str):
            return _FakeHttpResponse(resp)
        return _FakeHttpResponse(str(resp))


class TelegramNotifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.conn = connect(self.db_path)
        init_db(self.conn)
        init_telegram_tables(self.conn)
        init_seen_provider_ids(self.conn)
        self.conn.row_factory = sqlite3.Row

    def tearDown(self) -> None:
        self.conn.close()
        self.tmp.cleanup()

    # ------------------------------------------------------------------
    # _masked_html
    # ------------------------------------------------------------------

    def test_masked_html_masks_email(self) -> None:
        value = "client@example.com"
        result = _masked_html(value)
        self.assertIn("***@example.com", result)
        self.assertNotIn("client@", result)

    def test_masked_html_masks_mobile(self) -> None:
        value = "010-1234-5678"
        result = _masked_html(value)
        self.assertEqual(result, "010-****-****")

    def test_masked_html_html_escapes_ampersand(self) -> None:
        value = "A & B"
        result = _masked_html(value)
        self.assertIn("&amp;", result)
        self.assertNotIn("&", result.replace("&amp;", ""))

    def test_masked_html_empty_string(self) -> None:
        self.assertEqual(_masked_html(""), "")

    # ------------------------------------------------------------------
    # _replace_dashboard_link
    # ------------------------------------------------------------------

    def test_local_url_no_inline_button(self) -> None:
        text = _build_message_text("biz", "sender@example.com", "Test", "preview", "작업 필요", "http://127.0.0.1:8765")
        replaced = _replace_dashboard_link(text, "http://127.0.0.1:8765")
        # localhost URL는 인라인 버튼(a href)을 만들지 않아요.
        self.assertNotIn('href="http://127.0.0.1', replaced)
        # localhost URL는 본문 하단에 <code>로 기재돼요.
        self.assertIn("<code>http://127.0.0.1:8765/?account=...&amp;id=...</code>", replaced)

    def test_localhost_url_no_inline_button(self) -> None:
        text = _build_message_text("biz", "sender@example.com", "Test", "preview", "작업 필요", "http://localhost:8765")
        replaced = _replace_dashboard_link(text, "http://localhost:8765")
        self.assertNotIn('href="http://localhost', replaced)
        self.assertIn("<code>http://127.0.0.1:8765", replaced)

    def test_ipv6_localhost_no_inline_button(self) -> None:
        text = _build_message_text("biz", "sender@example.com", "Test", "preview", "작업 필요", "http://[::1]:8765")
        replaced = _replace_dashboard_link(text, "http://[::1]:8765")
        self.assertNotIn('href="http://', replaced)
        self.assertIn("<code>http://127.0.0.1:8765", replaced)

    def test_external_url_inline_button(self) -> None:
        text = _build_message_text("biz", "sender@example.com", "Test", "preview", "작업 필요", "https://example.com/dash")
        replaced = _replace_dashboard_link(text, "https://example.com/dash")
        self.assertIn('href="https://example.com/dash/?account=...&amp;id=..."', replaced)
        self.assertIn("대시보드에서 확인", replaced)

    def test_empty_dashboard_url_returns_original_text(self) -> None:
        text = "abc[DASHBOARD_LINK]xyz"
        self.assertEqual(_replace_dashboard_link(text, ""), "abc[DASHBOARD_LINK]xyz")

    # ------------------------------------------------------------------
    # build_notification_events — 3등급 분류
    # ------------------------------------------------------------------

    def _result(
        self,
        message_id: str,
        account: str = "biz",
        category: str = "확인 필요",
        subtype: str = "정보 공유(확인만)",
        visibility: str = "notify",
        high_risk_reasons: tuple = (),
        attachment_flag: str = "",
        draft_eligible: bool = False,
        reason: str = "test",
        confidence: float = 0.8,
        sender: str = "sender@example.com",
        subject: str = "Test",
        action: str = "정보 확인",
    ) -> ClassificationResult:
        return ClassificationResult(
            message_id=message_id,
            account=account,
            sender=sender,
            subject=subject,
            category=category,
            reason=reason,
            confidence=confidence,
            subtype=subtype,
            action=action,
            high_risk_reasons=high_risk_reasons,
            draft_eligible=draft_eligible,
            draft_block_reasons=(),
            attachment_required=False,
            attachment_flag=attachment_flag,
            visibility=visibility,
            ambiguity=False,
        )

    def test_spam_visibility_none_returns_no_events(self) -> None:
        result = self._result("<spam@example.com>", category="광고성·스팸", visibility="none")
        events = build_notification_events(result, "biz")
        self.assertEqual(events, [])

    def test_work_tier1_reply(self) -> None:
        result = self._result("<work@example.com>", category="작업 필요", subtype="답변 필요(초안 대상)", action="작업")
        events = build_notification_events(result, "biz")
        self.assertEqual(len(events), 1)
        event_type, tier, disable_notification = events[0]
        self.assertEqual(event_type, "reply_work_highrisk")
        self.assertEqual(tier, 1)
        self.assertFalse(disable_notification)

    def test_reply_tier1(self) -> None:
        result = self._result("<reply@example.com>", category="답장 필요", subtype="답변 필요(초안 대상)", action="답장")
        events = build_notification_events(result, "biz")
        self.assertEqual(len(events), 1)
        event_type, tier, disable_notification = events[0]
        self.assertEqual(event_type, "reply_work_highrisk")
        self.assertEqual(tier, 1)
        self.assertFalse(disable_notification)

    def test_high_risk_tier1(self) -> None:
        result = self._result("<risk@example.com>", category="확인 필요", high_risk_reasons=("의심스러운 첨부",))
        events = build_notification_events(result, "biz")
        self.assertEqual(len(events), 1)
        event_type, tier, disable_notification = events[0]
        self.assertEqual(tier, 1)
        self.assertFalse(disable_notification)

    def test_attachment_flag_tier1(self) -> None:
        result = self._result("<attach@example.com>", category="확인 필요", attachment_flag="1")
        events = build_notification_events(result, "biz")
        self.assertEqual(len(events), 1)
        event_type, tier, disable_notification = events[0]
        self.assertEqual(tier, 1)
        self.assertFalse(disable_notification)

    def test_check_tier2_silent(self) -> None:
        result = self._result("<check@example.com>", category="확인 필요", subtype="정보 공유(확인만)")
        events = build_notification_events(result, "biz")
        self.assertEqual(len(events), 1)
        event_type, tier, disable_notification = events[0]
        self.assertEqual(event_type, "check_needed")
        self.assertEqual(tier, 2)
        self.assertTrue(disable_notification)

    def test_normal_category_no_event(self) -> None:
        result = self._result("<normal@example.com>", category="보통")
        events = build_notification_events(result, "biz")
        self.assertEqual(events, [])

    # ------------------------------------------------------------------
    # send_telegram
    # ------------------------------------------------------------------

    def test_send_telegram_success(self) -> None:
        opener = FakeOpener([{"body": '{"ok": true, "result": {"message_id": "123"}}'}])
        result = send_telegram("TEST_TOKEN", "123456", "<b>test</b>", disable_notification=True, opener=opener)
        self.assertTrue(result["ok"])
        self.assertEqual(len(opener.calls), 1)
        call = opener.calls[0]
        payload = json.loads(call["data"].decode("utf-8"))
        self.assertEqual(payload["chat_id"], "123456")
        self.assertEqual(payload["parse_mode"], "HTML")
        self.assertTrue(payload["disable_notification"])
        self.assertEqual(payload["link_preview_options"], {"is_disabled": True})

    def test_send_telegram_disable_notification_true(self) -> None:
        opener = FakeOpener([{"body": '{"ok": true}'}])
        result = send_telegram("TOKEN", "CHAT", "text", disable_notification=True, opener=opener)
        self.assertTrue(result["ok"])
        payload = json.loads(opener.calls[0]["data"].decode("utf-8"))
        self.assertTrue(payload["disable_notification"])

    def test_send_telegram_http_error_returns_error(self) -> None:
        opener = FakeOpener([urllib.error.HTTPError("url", 400, "Bad Request", None, io.BytesIO(b'{"error":"bad"}'))])
        result = send_telegram("TOKEN", "CHAT", "text", opener=opener)
        self.assertIn("error", result)
        self.assertEqual(result["error"]["code"], 400)

    def test_send_telegram_url_error_returns_error(self) -> None:
        opener = FakeOpener([urllib.error.URLError("connection refused")])
        result = send_telegram("TOKEN", "CHAT", "text", opener=opener)
        self.assertIn("error", result)
        self.assertEqual(result["error"]["code"], 0)

    def test_send_telegram_none_response_returns_error(self) -> None:
        # 빈 본문 응답이 오면 send_telegram이 error dict를 반환해요.
        opener = FakeOpener([""])
        result = send_telegram("TOKEN", "CHAT", "text", opener=opener)
        self.assertIn("error", result)
        self.assertIn(result["error"]["body"], ["응답을 받지 못했어요", "JSON 파싱 실패"])

    # ------------------------------------------------------------------
    # should_send_auth_stopped — 쿨다운
    # ------------------------------------------------------------------

    def test_auth_stopped_no_history_sends(self) -> None:
        self.assertTrue(should_send_auth_stopped(self.conn, "biz"))

    def test_auth_stopped_within_cooldown_blocks(self) -> None:
        now = datetime.now(timezone.utc)
        self.conn.execute(
            "INSERT INTO telegram_notifications (account, message_id, event_type, tier, status, preview_masked, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("biz", "-", "auth_stopped", 1, "sent", "biz 인증 끊김", now.isoformat(timespec="seconds")),
        )
        self.conn.commit()
        self.assertFalse(should_send_auth_stopped(self.conn, "biz"))

    def test_auth_stopped_after_cooldown_sends(self) -> None:
        old = datetime.now(timezone.utc) - timedelta(hours=7)
        self.conn.execute(
            "INSERT INTO telegram_notifications (account, message_id, event_type, tier, status, preview_masked, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("biz", "-", "auth_stopped", 1, "sent", "biz 인증 끊김", old.isoformat(timespec="seconds")),
        )
        self.conn.commit()
        self.assertTrue(should_send_auth_stopped(self.conn, "biz"))

    def test_auth_stopped_different_account_not_affected(self) -> None:
        now = datetime.now(timezone.utc)
        self.conn.execute(
            "INSERT INTO telegram_notifications (account, message_id, event_type, tier, status, preview_masked, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("worua19", "-", "auth_stopped", 1, "sent", "worua19 인증 끊김", now.isoformat(timespec="seconds")),
        )
        self.conn.commit()
        self.assertTrue(should_send_auth_stopped(self.conn, "biz"))

    # ------------------------------------------------------------------
    # notify_run
    # ------------------------------------------------------------------

    def test_notify_run_sends_tier1_immediate(self) -> None:
        result = self._result("<tier1@example.com>", category="작업 필요", subtype="답변 필요(초안 대상)")
        opener = FakeOpener([_FakeHttpResponse('{"ok": true, "result": {"message_id": "1"}}')])
        outcome = notify_run(
            self.conn, None, [result], "biz",
            body_preview_fn=lambda r: r.subject,
            bot_token="TOKEN", chat_id="CHAT",
            dashboard_url="http://127.0.0.1:8765",
            opener=opener,
        )
        self.assertEqual(outcome["sent"], ["<tier1@example.com>"])
        self.assertEqual(outcome["bundled"], [])
        self.assertEqual(outcome["failed"], [])
        rows = self.conn.execute("SELECT status, tier FROM telegram_notifications WHERE message_id = ?", ("<tier1@example.com>",)).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "sent")
        self.assertEqual(rows[0]["tier"], 1)

    def test_notify_run_sends_tier2_silent(self) -> None:
        result = self._result("<tier2@example.com>", category="확인 필요", subtype="정보 공유(확인만)")
        opener = FakeOpener([_FakeHttpResponse('{"ok": true, "result": {"message_id": "2"}}')])
        outcome = notify_run(
            self.conn, None, [result], "biz",
            body_preview_fn=lambda r: r.subject,
            bot_token="TOKEN", chat_id="CHAT",
            dashboard_url="http://127.0.0.1:8765",
            opener=opener,
        )
        self.assertEqual(outcome["bundled"], ["<tier2@example.com>"])
        self.assertEqual(outcome["sent"], [])
        rows = self.conn.execute("SELECT status, tier FROM telegram_notifications WHERE message_id = ?", ("<tier2@example.com>",)).fetchall()
        self.assertEqual(rows[0]["status"], "sent")
        self.assertEqual(rows[0]["tier"], 2)

    def test_notify_run_skipped_on_duplicate(self) -> None:
        result = self._result("<dup@example.com>", category="작업 필요")
        self.conn.execute(
            "INSERT INTO telegram_notifications (account, message_id, event_type, tier, status, preview_masked, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("biz", "<dup@example.com>", "notification", 1, "sent", "마스킹", "2026-12-28T00:00:00+00:00"),
        )
        self.conn.commit()
        opener = FakeOpener([_FakeHttpResponse('{"ok": true}')])
        outcome = notify_run(
            self.conn, None, [result], "biz",
            body_preview_fn=lambda r: r.subject,
            bot_token="TOKEN", chat_id="CHAT",
            dashboard_url="",
            opener=opener,
        )
        self.assertEqual(outcome["skipped"], ["<dup@example.com>"])
        self.assertEqual(outcome["sent"], [])
        self.assertEqual(len(opener.calls), 0)

    def test_notify_run_failed_on_send_error(self) -> None:
        result = self._result("<fail@example.com>", category="작업 필요")
        opener = FakeOpener([urllib.error.HTTPError("url", 400, "Bad", None, io.BytesIO(b'{"error":"bad"}'))])
        outcome = notify_run(
            self.conn, None, [result], "biz",
            body_preview_fn=lambda r: r.subject,
            bot_token="TOKEN", chat_id="CHAT",
            dashboard_url="",
            opener=opener,
        )
        self.assertEqual(outcome["failed"], ["<fail@example.com>"])
        rows = self.conn.execute("SELECT status, error_type FROM telegram_notifications WHERE message_id = ?", ("<fail@example.com>",)).fetchall()
        self.assertEqual(rows[0]["status"], "failed")
        self.assertTrue(rows[0]["error_type"] is not None and len(rows[0]["error_type"]) > 0)

    def test_notify_run_auth_stopped_sends(self) -> None:
        opener = FakeOpener([_FakeHttpResponse('{"ok": true, "result": {"message_id": "auth"}}')])
        outcome = notify_run(
            self.conn, None, [], "biz",
            body_preview_fn=None,
            bot_token="TOKEN", chat_id="CHAT",
            dashboard_url="",
            auth_stopped=True,
            opener=opener,
        )
        self.assertIn("auth_stopped:biz", outcome["sent"])

    def test_notify_run_auth_stopped_cooldown_blocks(self) -> None:
        now = datetime.now(timezone.utc)
        self.conn.execute(
            "INSERT INTO telegram_notifications (account, message_id, event_type, tier, status, preview_masked, sent_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("biz", "-", "auth_stopped", 1, "sent", "biz 인증 끊김", now.isoformat(timespec="seconds")),
        )
        self.conn.commit()
        opener = FakeOpener([_FakeHttpResponse('{"ok": true}')])
        outcome = notify_run(
            self.conn, None, [], "biz",
            body_preview_fn=None,
            bot_token="TOKEN", chat_id="CHAT",
            dashboard_url="",
            auth_stopped=True,
            opener=opener,
        )
        self.assertNotIn("auth_stopped:biz", outcome["sent"])
        self.assertNotIn("auth_stopped:biz", outcome["failed"])

    def test_notify_run_local_url_no_inline_button_in_body(self) -> None:
        result = self._result("<local@example.com>", category="작업 필요")
        opener = FakeOpener([_FakeHttpResponse('{"ok": true}')])
        notify_run(
            self.conn, None, [result], "biz",
            body_preview_fn=lambda r: r.subject,
            bot_token="TOKEN", chat_id="CHAT",
            dashboard_url="http://127.0.0.1:8765",
            opener=opener,
        )
        call = opener.calls[0]
        payload = json.loads(call["data"].decode("utf-8"))
        text = payload["text"]
        self.assertNotIn('href="http://127.0.0.1', text)
        self.assertIn("<code>http://127.0.0.1:8765/?account=...&amp;id=...</code>", text)

    def test_notify_run_external_url_inline_button_in_body(self) -> None:
        result = self._result("<ext@example.com>", category="작업 필요")
        opener = FakeOpener([_FakeHttpResponse('{"ok": true}')])
        notify_run(
            self.conn, None, [result], "biz",
            body_preview_fn=lambda r: r.subject,
            bot_token="TOKEN", chat_id="CHAT",
            dashboard_url="https://example.com/dash",
            opener=opener,
        )
        call = opener.calls[0]
        payload = json.loads(call["data"].decode("utf-8"))
        text = payload["text"]
        self.assertIn('href="https://example.com/dash/?account=...&amp;id=..."', text)

    # ------------------------------------------------------------------
    # _build_auth_stopped_text
    # ------------------------------------------------------------------

    def test_auth_stopped_text_contains_account(self) -> None:
        text = _build_auth_stopped_text("biz", "")
        self.assertIn("biz", text)
        self.assertIn("계정 인증 끊김", text)

    def test_auth_stopped_text_local_url(self) -> None:
        text = _build_auth_stopped_text("biz", "http://127.0.0.1:8765")
        replaced = _replace_dashboard_link(text, "http://127.0.0.1:8765")
        self.assertNotIn('href="http://127.0.0.1', replaced)
        self.assertIn("<code>http://127.0.0.1:8765/?account=...&amp;id=...</code>", replaced)


if __name__ == "__main__":
    unittest.main()
