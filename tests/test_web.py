from __future__ import annotations

import base64
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = str(Path(__file__).resolve().parent)
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web"))
sys.path.insert(0, TESTS_DIR)

from mailbot import collector
from mailbot.gateway import AuthError
from mailbot.model import ClassificationResult, MailMessage
from mailbot.storage import connect, init_db, record_message, store_body
from helpers import make_message
from server import App, Server


class FakeCrypto:
    def protect(self, plaintext: bytes) -> bytes:
        return b"ENC:" + base64.b64encode(plaintext)

    def unprotect(self, ciphertext: bytes) -> bytes:
        return base64.b64decode(ciphertext[4:])


class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmp.name) / "test.db"
        settings = json.loads(
            (ROOT / "sample/smoke_settings.json").read_text(encoding="utf-8")
        )
        settings["paths"]["db"] = str(cls.db_path)
        cls.settings_path = Path(cls.tmp.name) / "settings.json"
        cls.settings_path.write_text(
            json.dumps(settings, ensure_ascii=False), encoding="utf-8"
        )
        cls.app = App(
            str(cls.settings_path),
            str(ROOT / "config/draft_policy.json"),
            body_crypto=FakeCrypto(),
        )
        cls.server = Server(("127.0.0.1", 0), cls.app, max_concurrency=1)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.app.close()
        cls.tmp.cleanup()

    def request(self, method, path, payload=None, headers=None, raw=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = raw
        hdrs = dict(headers or {})
        if payload is not None and raw is None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                body = resp.read()
                return resp.status, json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            body = exc.read()
            try:
                return exc.code, json.loads(body)
            except Exception:
                return exc.code, {"raw": body.decode("utf-8", "replace")}

    @staticmethod
    def eml_bytes(path: Path) -> str:
        return base64.b64encode(path.read_bytes()).decode("ascii")

    def insert_message(self) -> None:
        connection = connect(self.db_path)
        init_db(connection)
        message = MailMessage(
            message_id="<test-state@example.com>",
            account="biz",
            account_type="gmail",
            sender="client@example.com",
            subject="분류 근거 확인용 메일",
            body_text="테스트 본문",
        )
        result = ClassificationResult(
            message_id=message.message_id,
            account="biz",
            sender=message.sender,
            subject=message.subject,
            category="확인 필요",
            reason="테스트용 분류 근거입니다.",
            confidence=0.8,
            subtype="정보 공유(확인만)",
            action="정보 확인",
            draft_eligible=False,
            draft_block_reasons=("정보 공유는 확인만",),
            visibility="notify",
        )
        record_message(
            connection, message, result, "2026-12-23T00:00:00+00:00"
        )
        connection.close()

    def test_state_includes_reason_and_block_reasons(self) -> None:
        self.insert_message()
        status, data = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        item = next(
            row
            for row in data["messages"]
            if row["message_id"] == "<test-state@example.com>"
        )
        self.assertIn("테스트용 분류 근거", item["reason"])
        self.assertIn("정보 공유는 확인만", item["draft_block_reasons"])

    def test_classify_draft_and_approve(self) -> None:
        raw = self.eml_bytes(ROOT / "sample/smoke/work-request.eml")
        status, data = self.request(
            "POST", "/api/classify", {"raw_base64": raw, "account": "biz"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["result"]["category"], "작업 필요")
        self.assertTrue(data["result"]["draft_eligible"])

        status, data = self.request(
            "POST", "/api/draft", {"raw_base64": raw, "account": "biz"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["allowed"])
        self.assertTrue(data["draft"]["text"])
        message_id = data["result"]["message_id"]
        usage_date = data["usage_date"]

        status, data = self.request(
            "POST",
            "/api/approve",
            {
                "account": "biz",
                "message_id": message_id,
                "usage_date": usage_date,
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], "approved")

    def test_draft_and_cancel(self) -> None:
        message = EmailMessage()
        message["From"] = "client@example.com"
        message["To"] = "biz@publikgasan.com"
        message["Subject"] = "홈페이지 제작 요청"
        message["Message-ID"] = "<test-cancel@example.com>"
        message.set_content(
            "홈페이지 제작을 진행해 주세요. 범위와 일정을 알려주세요."
        )
        raw = base64.b64encode(message.as_bytes()).decode("ascii")

        status, data = self.request(
            "POST", "/api/draft", {"raw_base64": raw, "account": "biz"}
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["allowed"])
        self.assertTrue(data["draft"]["text"])

        status, data = self.request(
            "POST",
            "/api/cancel",
            {
                "account": "biz",
                "message_id": data["result"]["message_id"],
                "usage_date": data["usage_date"],
            },
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["status"], "cancelled")

    def test_rejects_foreign_origin_and_host(self) -> None:
        raw = self.eml_bytes(ROOT / "sample/smoke/work-request.eml")
        status, data = self.request(
            "POST",
            "/api/classify",
            {"raw_base64": raw, "account": "biz"},
            headers={"Origin": "http://evil.example"},
        )
        self.assertEqual(status, 400)
        self.assertIn("출처", data.get("error", ""))

        status, data = self.request(
            "POST",
            "/api/classify",
            {"raw_base64": raw, "account": "biz"},
            headers={"Host": "evil.example"},
        )
        self.assertEqual(status, 400)
        self.assertIn("호스트", data.get("error", ""))

    def test_invalid_input_returns_400(self) -> None:
        status, data = self.request(
            "POST",
            "/api/classify",
            headers={"Content-Type": "application/json"},
            raw=b"not json",
        )
        self.assertEqual(status, 400)

        status, data = self.request(
            "POST",
            "/api/classify",
            {"raw_base64": "!!!not-base64!!!", "account": "biz"},
        )
        self.assertEqual(status, 400)

        status, data = self.request(
            "POST",
            "/api/classify",
            {"account": "biz"},
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 400)

    def _insert_draftable(
        self,
        message_id: str,
        body: str,
        expired: bool = False,
        store: bool = True,
    ) -> None:
        connection = connect(self.db_path)
        init_db(connection)
        message = MailMessage(
            message_id=message_id,
            account="biz",
            account_type="gmail",
            sender="client@example.com",
            subject="임시 본문 작업 요청",
            body_text=body,
        )
        result = ClassificationResult(
            message_id=message_id,
            account="biz",
            sender=message.sender,
            subject=message.subject,
            category="작업 필요",
            reason="작업 요청",
            confidence=0.8,
            subtype="답변 필요(초안 대상)",
            action="작업",
            draft_eligible=True,
            visibility="notify",
        )
        record_message(connection, message, result, "2026-12-23T00:00:00+00:00")
        if store:
            store_body(
                connection,
                "biz",
                message_id,
                body,
                1 if expired else 30,
                crypto=FakeCrypto(),
                now=datetime(2020, 1, 1, tzinfo=timezone.utc) if expired else None,
            )
        connection.close()

    def test_draft_from_body_creates_draft_without_storing_text(self) -> None:
        self._insert_draftable(
            "<from-body@example.com>",
            "홈페이지 제작을 진행해 주세요. 범위와 일정을 알려주세요.",
        )
        status, data = self.request(
            "POST",
            "/api/draft-from-body",
            {"account": "biz", "message_id": "<from-body@example.com>"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(data["allowed"])
        self.assertTrue(data["draft"]["text"])

        connection = connect(self.db_path)
        columns = [
            row["name"]
            for row in connection.execute("PRAGMA table_info(draft_reservations)")
        ]
        self.assertNotIn("text", columns)
        row = connection.execute(
            "SELECT ciphertext FROM message_bodies WHERE message_id = ?",
            ("<from-body@example.com>",),
        ).fetchone()
        self.assertNotIn(data["draft"]["text"].encode("utf-8"), bytes(row["ciphertext"]))
        connection.close()

    def test_draft_from_body_expired_guidance(self) -> None:
        self._insert_draftable("<expired-body@example.com>", "만료 본문", expired=True)
        status, data = self.request(
            "POST",
            "/api/draft-from-body",
            {"account": "biz", "message_id": "<expired-body@example.com>"},
        )
        self.assertEqual(status, 409)
        self.assertIn("임시 본문이 없거나 만료됐어요", data["error"])

    def test_draft_from_body_missing_guidance(self) -> None:
        self._insert_draftable(
            "<missing-body@example.com>",
            "본문 없음",
            store=False,
        )
        status, data = self.request(
            "POST",
            "/api/draft-from-body",
            {"account": "biz", "message_id": "<missing-body@example.com>"},
        )
        self.assertEqual(status, 409)
        self.assertIn("임시 본문이 없거나 만료됐어요", data["error"])

    def test_collect_success_and_refresh(self) -> None:
        message = make_message(
            "수집 작업 요청",
            "홈페이지 제작을 진행해 주세요. 범위와 일정을 알려주세요.",
            sender="client@example.com",
            account="biz",
            message_id="<collect-success@example.com>",
        )

        class FakeGateway:
            def __init__(self, account):
                self.account = account

            def fetch_new(self, limit):
                return [message] if self.account.id == "biz" else []

        def fake_build(account, secrets):
            return FakeGateway(account)

        with patch.object(collector, "build_gateway", side_effect=fake_build):
            status, data = self.request("POST", "/api/collect", {})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["account_status"]["biz"], "ok")
        self.assertEqual(data["account_counts"]["biz"]["processed"], 1)
        self.assertEqual(data["duplicates"], 0)
        self.assertEqual(data["failures"], [])

        status, state = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertTrue(
            any(
                row["message_id"] == "<collect-success@example.com>"
                for row in state["messages"]
            )
        )

    def test_collect_auth_failure(self) -> None:
        def fake_build(account, secrets):
            raise AuthError("자격증명 없음")

        with patch.object(collector, "build_gateway", side_effect=fake_build):
            status, data = self.request("POST", "/api/collect", {})
        self.assertEqual(status, 200)
        self.assertTrue(
            all(value == "auth_stopped" for value in data["account_status"].values())
        )
        self.assertEqual(data["processed"], 0)

    def test_collect_lock_returns_429(self) -> None:
        self.app.collect_lock.acquire()
        try:
            status, data = self.request("POST", "/api/collect", {})
            self.assertEqual(status, 429)
            self.assertIn("이미 실행", data["error"])
        finally:
            self.app.collect_lock.release()

    def test_concurrency_limit_returns_429(self) -> None:
        self.server.concurrency.acquire()
        try:
            status, data = self.request("GET", "/api/state")
            self.assertEqual(status, 429)
            self.assertIn("상한", data.get("error", ""))
        finally:
            self.server.concurrency.release()
        status, data = self.request("GET", "/api/state")
        self.assertEqual(status, 200)

    # ------------------------------------------------------------------
    # /api/state 신규 필드
    # ------------------------------------------------------------------

    def test_state_includes_summary(self) -> None:
        status, data = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertIn("summary", data)
        summary = data["summary"]
        self.assertIn("category_counts", summary)
        self.assertIn("spam_count", summary)
        self.assertIn("spam_rate", summary)
        self.assertIn("high_risk_count", summary)
        self.assertIn("check_needed_total", summary)
        self.assertIn("reply_count", summary)
        self.assertIn("work_count", summary)
        self.assertIn("notify_count", summary)

    def test_state_includes_shadow(self) -> None:
        status, data = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertIn("shadow", data)
        shadow = data["shadow"]
        self.assertIn("window_days", shadow)
        self.assertIn("generated_at", shadow)
        self.assertIn("runs_total", shadow)
        self.assertIn("processed_in_runs", shadow)
        self.assertIn("spam_rate", shadow) or True

    def test_state_includes_recent_runs(self) -> None:
        status, data = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertIn("recent_runs", data)
        runs = data["recent_runs"]
        self.assertIsInstance(runs, list)

    def test_state_includes_account_health(self) -> None:
        status, data = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertIn("account_health", data)
        health = data["account_health"]
        for account in self.app.settings.accounts:
            self.assertIn(account.id, health)
            self.assertIn("last_status", health[account.id])
            self.assertIn("last_success_at", health[account.id])

    def test_state_includes_telegram(self) -> None:
        status, data = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertIn("telegram", data)
        tg = data["telegram"]
        self.assertIn("configured", tg)
        self.assertIn("enabled", tg)
        self.assertIn("logs", tg)
        self.assertIn("counts_by_account", tg)

    # ------------------------------------------------------------------
    # /api/telegram/test
    # ------------------------------------------------------------------

    def test_telegram_test_without_keyring_returns_400(self) -> None:
        """텔레그램 토큰이 키링에 없으면 400과 등록 명령 안내를 반환."""
        status, data = self.request("POST", "/api/telegram/test", {})
        self.assertEqual(status, 400)
        self.assertIn("error", data)
        self.assertIn("키링", data["error"])
        self.assertIn("auth-telegram", data.get("setup", ""))

    def test_telegram_test_with_mock_opens_successfully(self) -> None:
        """키링에 토큰·채팅 ID가 등록된 상태로 mock 발송 성공."""
        from mailbot.secrets import SecretStore

        class _FakeTelegramSecrets:
            def get(self, account_id, name):
                if account_id == "telegram" and name == "bot_token":
                    return "mock-bot-token-12345"
                if account_id == "telegram" and name == "chat_id":
                    return "987654321"
                raise Exception("unexpected key")

        self.app.secrets = _FakeTelegramSecrets()

        captured_payload = {}

        class _FakeResponse:
            status = 200

            def read(self):
                return json.dumps({
                    "ok": True,
                    "result": {"message_id": "test-msg-001"},
                }).encode("utf-8")

        def fake_urlopen(request, timeout=None):
            captured_payload["data"] = json.loads(request.data.decode("utf-8"))
            return _FakeResponse()

        with patch("mailbot.telegram_notify.urllib.request.urlopen", side_effect=fake_urlopen):
            status, data = self.request("POST", "/api/telegram/test", {})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIn("message", data)
        self.assertIn("chat_id", captured_payload["data"])
        self.assertEqual(captured_payload["data"]["chat_id"], "987654321")
        self.assertEqual(captured_payload["data"]["parse_mode"], "HTML")
        self.assertTrue(captured_payload["data"]["disable_notification"])


if __name__ == "__main__":
    unittest.main()