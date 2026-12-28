from __future__ import annotations

import base64
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "web"))

from server import App, Server


class _FakeCrypto:
    def protect(self, plaintext: bytes) -> bytes:
        return b"ENC:" + base64.b64encode(plaintext)

    def unprotect(self, ciphertext: bytes) -> bytes:
        return base64.b64decode(ciphertext[4:])


class WebDemoCorsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmp.name) / "cors-test.db"
        settings = json.loads(
            (ROOT / "sample/smoke_settings.json").read_text(encoding="utf-8")
        )
        settings["paths"]["db"] = str(cls.db_path)
        cls.settings_path = Path(cls.tmp.name) / "settings.json"
        cls.settings_path.write_text(
            json.dumps(settings, ensure_ascii=False), encoding="utf-8"
        )
        cls.app = App(str(cls.settings_path), body_crypto=_FakeCrypto())
        cls.server = Server(("127.0.0.1", 0), cls.app, max_concurrency=4)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.app.close()
        cls.tmp.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            hdrs = dict(headers or {})
            conn.request(method, path, body=body, headers=hdrs)
            resp = conn.getresponse()
            raw = resp.read()
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            parsed = json.loads(raw.decode("utf-8")) if raw else {}
            return resp.status, resp_headers, parsed
        finally:
            conn.close()

    def test_options_demo_send_allows_github_pages_with_pna(self) -> None:
        status, headers, _ = self._request(
            "OPTIONS",
            "/api/demo/send",
            headers={
                "Origin": "https://hellomik2.github.io",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
                "Access-Control-Request-Private-Network": "true",
            },
        )
        self.assertEqual(status, 204)
        self.assertEqual(headers.get("access-control-allow-origin"), "https://hellomik2.github.io")
        self.assertEqual(headers.get("access-control-allow-private-network"), "true")
        self.assertIn("POST", headers.get("access-control-allow-methods", ""))
        self.assertIn("Content-Type", headers.get("access-control-allow-headers", ""))

    def test_get_demo_result_allows_github_pages(self) -> None:
        status, headers, data = self._request(
            "GET",
            "/api/demo/result",
            headers={"Origin": "https://hellomik2.github.io"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), "https://hellomik2.github.io")
        self.assertEqual(headers.get("access-control-allow-private-network"), "true")
        self.assertIn("results", data)

    def test_post_demo_send_allows_github_pages(self) -> None:
        fake_log = {
            "generated_at": "2026-12-29T08:00:00+09:00",
            "sent_count": 3,
            "total_count": 3,
            "results": [{"account": "biz", "send_status": "sent"}],
        }
        with patch("web.demo_send.run_demo_send", return_value=fake_log):
            status, headers, data = self._request(
                "POST",
                "/api/demo/send",
                body=b"{}",
                headers={
                    "Origin": "https://hellomik2.github.io",
                    "Content-Type": "application/json",
                },
            )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), "https://hellomik2.github.io")
        self.assertEqual(headers.get("access-control-allow-private-network"), "true")
        self.assertEqual(data["sent_count"], 3)

    def test_private_state_blocks_github_pages_origin(self) -> None:
        status, headers, data = self._request(
            "GET",
            "/api/state",
            headers={"Origin": "https://hellomik2.github.io"},
        )
        self.assertEqual(status, 400)
        self.assertNotIn("access-control-allow-origin", headers)
        self.assertIn("출처", data.get("error", ""))

        opt_status, opt_headers, _ = self._request(
            "OPTIONS",
            "/api/state",
            headers={"Origin": "https://hellomik2.github.io"},
        )
        self.assertEqual(opt_status, 403)
        self.assertNotIn("access-control-allow-origin", opt_headers)

    def test_demo_send_blocks_unknown_origin(self) -> None:
        status, headers, data = self._request(
            "POST",
            "/api/demo/send",
            body=b"{}",
            headers={
                "Origin": "https://evil.example.com",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(status, 400)
        self.assertNotIn("access-control-allow-origin", headers)
        self.assertIn("출처", data.get("error", ""))

    def test_options_and_post_demo_digest_allows_github_pages_and_sends_10_each(self) -> None:
        opt_status, opt_headers, _ = self._request(
            "OPTIONS",
            "/api/demo/digest",
            headers={
                "Origin": "https://hellomik2.github.io",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
                "Access-Control-Request-Private-Network": "true",
            },
        )
        self.assertEqual(opt_status, 204)
        self.assertEqual(opt_headers.get("access-control-allow-origin"), "https://hellomik2.github.io")
        self.assertEqual(opt_headers.get("access-control-allow-private-network"), "true")

        class _FakeSecrets:
            def get(self, account_id, name):
                if account_id == "telegram" and name == "bot_token":
                    return "fake-token"
                if account_id == "telegram" and name == "chat_id":
                    return "123456"
                raise KeyError(name)

        original_secrets = self.app.secrets
        self.app.secrets = _FakeSecrets()
        sent_calls = []

        def fake_send_telegram(bot_token, chat_id, text, disable_notification=False, reply_markup=None, opener=None):
            sent_calls.append({"text": text, "reply_markup": reply_markup})
            return {"ok": True, "result": {"message_id": len(sent_calls)}}

        try:
            with patch("mailbot.telegram_notify.send_telegram", side_effect=fake_send_telegram):
                status, headers, data = self._request(
                    "POST",
                    "/api/demo/digest",
                    body=json.dumps({"slot": "both"}).encode("utf-8"),
                    headers={
                        "Origin": "https://hellomik2.github.io",
                        "Content-Type": "application/json",
                    },
                )
        finally:
            self.app.secrets = original_secrets

        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), "https://hellomik2.github.io")
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["sent"]), 2)
        self.assertEqual(data["sent"][0]["slot"], "am7")
        self.assertEqual(data["sent"][0]["count"], 10)
        self.assertEqual(data["sent"][1]["slot"], "pm7")
        self.assertEqual(data["sent"][1]["count"], 10)
        self.assertEqual(len(sent_calls), 2)
        self.assertIn("오전 7시 리스트업", sent_calls[0]["text"])
        self.assertIn("10.", sent_calls[0]["text"])
        self.assertIn("오후 7시 리스트업", sent_calls[1]["text"])
        self.assertIn("10.", sent_calls[1]["text"])
        self.assertLess(len(sent_calls[0]["text"]), 4096)
        self.assertLess(len(sent_calls[1]["text"]), 4096)
        self.assertIn("inline_keyboard", sent_calls[0]["reply_markup"])

    def test_demo_digest_rejects_invalid_slot_and_evil_origin(self) -> None:
        status, _, data = self._request(
            "POST",
            "/api/demo/digest",
            body=json.dumps({"slot": "midnight"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 400)
        self.assertIn("slot", data.get("error", ""))

        status2, headers2, _ = self._request(
            "POST",
            "/api/demo/digest",
            body=json.dumps({"slot": "am7"}).encode("utf-8"),
            headers={
                "Origin": "https://evil.example.com",
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(status2, 400)
        self.assertNotIn("access-control-allow-origin", headers2)


if __name__ == "__main__":
    unittest.main()
