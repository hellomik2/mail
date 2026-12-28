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

    def test_classify_only(self) -> None:
        raw = self.eml_bytes(ROOT / "sample/smoke/work-request.eml")
        status, data = self.request(
            "POST", "/api/classify", {"raw_base64": raw, "account": "biz"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["result"]["category"], "작업 필요")
        self.assertFalse(data["result"]["draft_eligible"])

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


    # ------------------------------------------------------------------
    # /assets/ 경로 탐색 차단 (Phase 1-1)
    # ------------------------------------------------------------------

    def _raw_request(self, method, path):
        """http.client로raw 요청을 보내 클라이언트의 경로 정리를 bypasses 해요."""
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest(method, path)
            conn.endheaders()
            resp = conn.getresponse()
            body = resp.read()
            try:
                return resp.status, json.loads(body)
            except Exception:
                return resp.status, {"raw": body.decode("utf-8", "replace")}
        finally:
            conn.close()

    def test_assets_rejects_windows_absolute_path(self) -> None:
        status, data = self._raw_request("GET", "/assets/C:\\Windows\\win.ini")
        self.assertEqual(status, 404)

    def test_assets_rejects_backslash_traversal(self) -> None:
        status, data = self._raw_request("GET", "/assets/x\\..\\..\\..\\server.py")
        self.assertEqual(status, 404)

    def test_assets_rejects_deep_backslash_traversal(self) -> None:
        status, data = self._raw_request("GET", "/assets/x\\..\\..\\..\\..\\config\\settings.json")
        self.assertEqual(status, 404)

    def test_assets_rejects_dot_prefix_traversal(self) -> None:
        status, data = self._raw_request("GET", "/app./../../../config/settings.json")
        self.assertEqual(status, 404)

    def test_assets_rejects_style_dot_traversal(self) -> None:
        status, data = self._raw_request("GET", "/style./../../../README.md")
        self.assertEqual(status, 404)

    def test_assets_allows_real_file(self) -> None:
        status, data = self._raw_request("GET", "/assets/demo-overlay.js")
        self.assertEqual(status, 200)

    def test_assets_rejects_nonexistent(self) -> None:
        status, data = self._raw_request("GET", "/assets/nope.js")
        self.assertEqual(status, 404)

    def test_root_returns_spa(self) -> None:
        status, data = self._raw_request("GET", "/")
        self.assertEqual(status, 200)

    # ------------------------------------------------------------------
    # 호스트 바인딩 제한 (Phase 1-2)
    # ------------------------------------------------------------------

    def test_server_rejects_non_localhost_host(self) -> None:
        with self.assertRaises(ValueError):
            Server(("0.0.0.0", 0), self.app)

    def test_server_accepts_localhost(self) -> None:
        s = Server(("127.0.0.1", 0), self.app)
        self.assertEqual(s.server_address[0], "127.0.0.1")
        s.server_close()


if __name__ == "__main__":
    unittest.main()