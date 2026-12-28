from __future__ import annotations

import io
import json
import sys
import tempfile
import types
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from mailbot.collector import run_once
from mailbot.config import AccountSettings, load_settings
from mailbot.gateway import AuthError, GmailGateway, TransientError
from mailbot.google_oauth import (
    GMAIL_READONLY_SCOPE,
    OAUTH_CLIENT_SERVICE,
    build_auth_url,
    import_client_json,
    refresh_access_token,
    token_is_expiring,
)
from mailbot.secrets import SecretStore
from mailbot.storage import connect

from helpers import make_message, write_config


class _FakeKeyring(types.ModuleType):
    def __init__(self, initial: dict[tuple[str, str], str] | None = None):
        super().__init__("keyring")
        self.values: dict[tuple[str, str], str] = dict(initial or {})

    def get_password(self, service: str, name: str) -> str | None:
        return self.values.get((service, name))

    def set_password(self, service: str, name: str, password: str) -> None:
        self.values[(service, name)] = password


def _gmail_account() -> AccountSettings:
    return AccountSettings(
        id="biz",
        address="biz@publikgasan.com",
        provider="gmail",
        allowed_senders=(),
        low_risk_types=(),
        draft_subtypes=(),
    )


def _http_error(code: int, body: bytes) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://oauth2.googleapis.com/token",
        code,
        "error",
        None,
        io.BytesIO(body),
    )


class GoogleOAuthTests(unittest.TestCase):
    def test_build_auth_url_requests_readonly_scope_only(self) -> None:
        url = build_auth_url(
            client_id="client-123",
            redirect_uri="http://127.0.0.1:9999/callback",
            state="state-abc",
            code_challenge="challenge-xyz",
            login_hint="biz@publikgasan.com",
        )
        self.assertIn("gmail.readonly", url)
        self.assertNotIn("gmail.send", url)
        self.assertNotIn("gmail.modify", url)
        self.assertIn("access_type=offline", url)
        self.assertIn("code_challenge_method=S256", url)
        self.assertIn("login_hint=biz%40publikgasan.com", url)

    def test_import_client_json_stores_in_keyring_without_returning_secret(self) -> None:
        kr = _FakeKeyring()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "client_secret.json"
            path.write_text(
                json.dumps(
                    {
                        "installed": {
                            "client_id": "1234567890-abcdefg.apps.googleusercontent.com",
                            "client_secret": "fake-client-secret-for-test",
                        }
                    }
                ),
                encoding="utf-8",
            )
            with patch.dict(sys.modules, {"keyring": kr}):
                masked = import_client_json(path, SecretStore())
        self.assertNotIn("fake-client-secret-for-test", masked)
        self.assertEqual(
            kr.values[(f"mailbot:{OAUTH_CLIENT_SERVICE}", "client_id")],
            "1234567890-abcdefg.apps.googleusercontent.com",
        )
        self.assertEqual(
            kr.values[(f"mailbot:{OAUTH_CLIENT_SERVICE}", "client_secret")],
            "fake-client-secret-for-test",
        )

    def test_token_is_expiring_checks_skew(self) -> None:
        now = datetime(2026, 12, 28, 1, 0, 0, tzinfo=timezone.utc)
        soon = (now + timedelta(seconds=60)).isoformat()
        later = (now + timedelta(minutes=30)).isoformat()
        self.assertTrue(token_is_expiring(soon, skew_seconds=120, now=now))
        self.assertFalse(token_is_expiring(later, skew_seconds=120, now=now))
        self.assertFalse(token_is_expiring(None, skew_seconds=120, now=now))

    def test_gmail_gateway_refreshes_on_401_and_retries_once(self) -> None:
        kr = _FakeKeyring(
            {
                ("mailbot:biz", "gmail_access_token"): "expired-access",
                ("mailbot:biz", "gmail_refresh_token"): "refresh-token-1",
                ("mailbot:google_oauth", "client_id"): "cid-1",
                ("mailbot:google_oauth", "client_secret"): "csec-1",
            }
        )
        api_calls: list[str] = []

        def fake_urlopen(request, timeout=None):
            if "oauth2.googleapis.com" in request.full_url:
                return io.BytesIO(
                    json.dumps({"access_token": "fresh-access", "expires_in": 3600}).encode("utf-8")
                )
            api_calls.append(request.headers.get("Authorization", ""))
            if len(api_calls) == 1:
                raise _http_error(401, b'{"error": "invalid_credentials"}')
            return io.BytesIO(b'{"messages": []}')

        with patch.dict(sys.modules, {"keyring": kr}):
            gateway = GmailGateway(_gmail_account(), SecretStore())
            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                data = gateway._get("https://gmail.googleapis.com/gmail/v1/users/me/messages")

        self.assertEqual(data, {"messages": []})
        self.assertEqual(api_calls, ["Bearer expired-access", "Bearer fresh-access"])
        self.assertEqual(kr.values[("mailbot:biz", "gmail_access_token")], "fresh-access")
        self.assertIn(("mailbot:biz", "gmail_token_expires_at"), kr.values)

    def test_gmail_gateway_proactively_refreshes_expiring_token(self) -> None:
        expired_iso = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
        kr = _FakeKeyring(
            {
                ("mailbot:biz", "gmail_access_token"): "stale-access",
                ("mailbot:biz", "gmail_refresh_token"): "refresh-token-1",
                ("mailbot:biz", "gmail_token_expires_at"): expired_iso,
                ("mailbot:google_oauth", "client_id"): "cid-1",
                ("mailbot:google_oauth", "client_secret"): "csec-1",
            }
        )
        seen_auth: list[str] = []

        def fake_urlopen(request, timeout=None):
            if "oauth2.googleapis.com" in request.full_url:
                return io.BytesIO(
                    json.dumps({"access_token": "proactive-access", "expires_in": 3600}).encode("utf-8")
                )
            seen_auth.append(request.headers.get("Authorization", ""))
            return io.BytesIO(b'{"ok": true}')

        with patch.dict(sys.modules, {"keyring": kr}):
            gateway = GmailGateway(_gmail_account(), SecretStore())
            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                gateway._get("https://gmail.googleapis.com/gmail/v1/users/me/messages")

        self.assertEqual(seen_auth, ["Bearer proactive-access"])

    def test_refresh_invalid_grant_raises_auth_error_without_secret_leak(self) -> None:
        kr = _FakeKeyring(
            {
                ("mailbot:biz", "gmail_access_token"): "expired-access",
                ("mailbot:biz", "gmail_refresh_token"): "refresh-secret-value",
                ("mailbot:google_oauth", "client_id"): "cid-1",
                ("mailbot:google_oauth", "client_secret"): "client-secret-value",
            }
        )

        def fake_urlopen(request, timeout=None):
            if "oauth2.googleapis.com" in request.full_url:
                raise _http_error(400, b'{"error": "invalid_grant"}')
            raise _http_error(401, b'{"error": "unauthorized"}')

        with patch.dict(sys.modules, {"keyring": kr}):
            gateway = GmailGateway(_gmail_account(), SecretStore())
            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                with self.assertRaises(AuthError) as ctx:
                    gateway._get("https://gmail.googleapis.com/gmail/v1/users/me/messages")

        message = str(ctx.exception)
        self.assertIn("만료", message)
        self.assertNotIn("refresh-secret-value", message)
        self.assertNotIn("client-secret-value", message)

    def test_refresh_500_maps_to_transient_error(self) -> None:
        kr = _FakeKeyring(
            {
                ("mailbot:biz", "gmail_access_token"): "expired-access",
                ("mailbot:biz", "gmail_refresh_token"): "refresh-token-1",
                ("mailbot:google_oauth", "client_id"): "cid-1",
                ("mailbot:google_oauth", "client_secret"): "csec-1",
            }
        )

        def fake_urlopen(request, timeout=None):
            if "oauth2.googleapis.com" in request.full_url:
                raise _http_error(503, b'{"error": "unavailable"}')
            raise _http_error(401, b'{"error": "unauthorized"}')

        with patch.dict(sys.modules, {"keyring": kr}):
            gateway = GmailGateway(_gmail_account(), SecretStore())
            with patch("urllib.request.urlopen", side_effect=fake_urlopen):
                with self.assertRaises(TransientError):
                    gateway._get("https://gmail.googleapis.com/gmail/v1/users/me/messages")

    def test_pilot_account_ids_limits_collection_to_one_account(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = write_config(
                root / "settings.json",
                [
                    {
                        "id": "biz",
                        "address": "biz@publikgasan.com",
                        "provider": "gmail",
                        "allowed_senders": [],
                        "low_risk_types": ["정보 공유(확인만)", "일정 확인"],
                        "draft_subtypes": ["답변 필요(초안 대상)"],
                    },
                    {
                        "id": "worua19",
                        "address": "worua19@naver.com",
                        "provider": "naver",
                        "allowed_senders": [],
                        "low_risk_types": ["정보 공유(확인만)", "일정 확인"],
                        "draft_subtypes": ["답변 필요(초안 대상)"],
                    },
                ],
            )
            settings = load_settings(cfg_path)
            called: list[str] = []

            class _FakeGateway:
                def __init__(self, account_id: str):
                    self.account_id = account_id

                def fetch_new(self, limit, since=None):
                    called.append(self.account_id)
                    return [
                        make_message(
                            "안내 메일",
                            "정보 공유드립니다.",
                            account=self.account_id,
                            message_id=f"<{self.account_id}@example.com>",
                            recipients=("worua19@naver.com",),
                        )
                    ]

            conn = connect(root / "mailbot.db")
            try:
                with patch(
                    "mailbot.collector.build_gateway",
                    side_effect=lambda acc, _sec: _FakeGateway(acc.id),
                ):
                    outcome = run_once(
                        settings,
                        conn,
                        SecretStore(),
                        account_ids=("worua19",),
                    )
            finally:
                conn.close()

        self.assertEqual(called, ["worua19"])
        self.assertEqual(list(outcome.account_status.keys()), ["worua19"])
        self.assertEqual(len(outcome.processed), 1)
        self.assertEqual(GMAIL_READONLY_SCOPE, "https://www.googleapis.com/auth/gmail.readonly")


if __name__ == "__main__":
    unittest.main()
