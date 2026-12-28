from __future__ import annotations

import io
import os
import unittest
from unittest.mock import patch

from mailbot.config import AccountSettings
from mailbot.gateway import (
    AuthError,
    GmailGateway,
    NaverGateway,
    RateLimitError,
    TransientError,
    build_gateway,
)
from mailbot.secrets import CredentialError, SecretStore


def gmail_account() -> AccountSettings:
    return AccountSettings(
        id="biz",
        address="biz@publikgasan.com",
        provider="gmail",
        allowed_senders=(),
        low_risk_types=(),
        draft_subtypes=(),
    )


def naver_account() -> AccountSettings:
    return AccountSettings(
        id="worua19",
        address="worua19@naver.com",
        provider="naver",
        allowed_senders=(),
        low_risk_types=(),
        draft_subtypes=(),
    )


class MissingSecrets:
    def get(self, account_id, name):
        raise CredentialError(f"missing {name}")


class _FakeSecrets:
    def __init__(self, values: dict[str, str]):
        self.values = values

    def get(self, account_id, name):
        if account_id not in self.values:
            raise CredentialError(f"missing {name}")
        return self.values[account_id]


class _FakeImap:
    def __init__(self, messages: dict[bytes, bytes], select_status: str = "OK"):
        self.messages = messages
        self.select_status = select_status
        self.calls: list[tuple] = []

    def login(self, user, password):
        self.calls.append(("login", user, password))
        return ("OK", [b"Login ok"])

    def select(self, mailbox, readonly=True):
        self.calls.append(("select", mailbox, readonly))
        if self.select_status != "OK":
            return ("NO", [b"select failed"])
        return ("OK", [b"1"])

    def search(self, *args):
        raise AssertionError("imap.search must not be used; uid search is required")

    def uid(self, command, *args):
        self.calls.append(("uid", command, args))
        if command == "search":
            return ("OK", [b"1 2 3"])
        if command == "fetch":
            uid = args[0]
            return ("OK", [(b"1", self.messages[uid])])
        raise AssertionError(f"unexpected uid command: {command}")

    def logout(self):
        self.calls.append(("logout",))


def _raw_email(message_id: str | None, body: str = "hello") -> bytes:
    headers = (
        "From: sender@example.com\n"
        "To: biz@publikgasan.com\n"
        "Subject: test\n"
    )
    if message_id:
        headers += f"Message-ID: {message_id}\n"
    return headers.encode("utf-8") + f"Content-Type: text/plain; charset=utf-8\n\n{body}".encode("utf-8")


class GatewayTests(unittest.TestCase):
    def _gateway(self) -> GmailGateway:
        return GmailGateway(gmail_account(), SecretStore(allow_env=True))

    def test_gmail_missing_credential_is_auth_error(self) -> None:
        gateway = GmailGateway(gmail_account(), MissingSecrets())
        with self.assertRaises(AuthError):
            gateway._get("https://example.test/test")

    def test_naver_connection_failure_is_transient(self) -> None:
        gateway = NaverGateway(naver_account(), SecretStore())
        with patch("mailbot.gateway.imaplib.IMAP4_SSL", side_effect=OSError("connection refused")):
            with patch("mailbot.gateway.time.sleep"):
                with self.assertRaises(TransientError):
                    gateway.fetch_new(5)

    def test_gmail_401_is_auth_error_without_retry(self) -> None:
        gateway = self._gateway()
        error = urllib_error_http(401)
        with patch.dict(os.environ, {"MAILBOT_BIZ_GMAIL_ACCESS_TOKEN": "token"}):
            with patch.object(gateway, "_refresh_token", side_effect=AuthError("refresh")):
                with patch("mailbot.gateway.urllib.request.urlopen", side_effect=error) as urlopen:
                    with self.assertRaises(AuthError):
                        gateway._get("https://example.test/test")
        self.assertEqual(urlopen.call_count, 1)

    def test_gmail_500_retries_once(self) -> None:
        gateway = self._gateway()
        calls = {"count": 0}

        def fake_urlopen(request, timeout=None):
            calls["count"] += 1
            if calls["count"] == 1:
                raise urllib_error_http(500)
            return io.BytesIO(b'{"ok": true}')

        with patch.dict(os.environ, {"MAILBOT_BIZ_GMAIL_ACCESS_TOKEN": "token"}):
            with patch("mailbot.gateway.urllib.request.urlopen", side_effect=fake_urlopen):
                with patch("mailbot.gateway.time.sleep"):
                    result = gateway._get("https://example.test/test")
        self.assertEqual(result, {"ok": True})
        self.assertEqual(calls["count"], 2)

    def test_gmail_429_exhausts_retries(self) -> None:
        gateway = self._gateway()
        with patch.dict(os.environ, {"MAILBOT_BIZ_GMAIL_ACCESS_TOKEN": "token"}):
            with patch("mailbot.gateway.urllib.request.urlopen", side_effect=urllib_error_http(429)):
                with patch("mailbot.gateway.time.sleep"):
                    with self.assertRaises(RateLimitError):
                        gateway._get("https://example.test/test")

    def test_build_gateway_matches_provider(self) -> None:
        self.assertIsInstance(build_gateway(gmail_account(), SecretStore()), GmailGateway)
        self.assertIsInstance(build_gateway(naver_account(), SecretStore()), NaverGateway)

    def test_naver_fetch_order_uses_select_uid_search_and_body_peek(self) -> None:
        gateway = NaverGateway(naver_account(), _FakeSecrets({"worua19": "app-password"}))
        fake = _FakeImap(
            {
                b"1": _raw_email("<original-1@example.com>"),
                b"2": _raw_email(None),
                b"3": _raw_email("<original-3@example.com>"),
            }
        )
        with patch("mailbot.gateway.imaplib.IMAP4_SSL", return_value=fake):
            messages = gateway._fetch_once(5)

        self.assertEqual(
            [message.message_id for message in messages],
            ["<original-1@example.com>", "<naver:2>", "<original-3@example.com>"],
        )
        self.assertEqual(fake.calls[0], ("login", "worua19@naver.com", "app-password"))
        self.assertEqual(fake.calls[1], ("select", "INBOX", True))
        self.assertEqual(fake.calls[2], ("uid", "search", (None, "UNSEEN")))
        self.assertEqual(fake.calls[3], ("uid", "fetch", (b"1", "(BODY.PEEK[])")))
        self.assertEqual(fake.calls[4], ("uid", "fetch", (b"2", "(BODY.PEEK[])")))
        self.assertEqual(fake.calls[5], ("uid", "fetch", (b"3", "(BODY.PEEK[])")))
        self.assertEqual(fake.calls[-1], ("logout",))

    def test_naver_select_failure_is_transient(self) -> None:
        gateway = NaverGateway(naver_account(), _FakeSecrets({"worua19": "app-password"}))
        fake = _FakeImap({}, select_status="NO")
        with patch("mailbot.gateway.imaplib.IMAP4_SSL", return_value=fake):
            with self.assertRaises(TransientError):
                gateway._fetch_once(5)
        self.assertIn(("select", "INBOX", True), fake.calls)


def urllib_error_http(code: int) -> urllib.error.HTTPError:
    import urllib.error

    return urllib.error.HTTPError(
        "https://example.test/test",
        code,
        "error",
        None,
        io.BytesIO(b'{"error":"test"}'),
    )


if __name__ == "__main__":
    unittest.main()
