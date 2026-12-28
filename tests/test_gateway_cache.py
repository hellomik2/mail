from __future__ import annotations

import io
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from mailbot.config import AccountSettings
from mailbot.gateway import GmailGateway, NaverGateway
from mailbot.model import MailMessage
from mailbot.secrets import CredentialError, SecretStore

HERE = __import__(__name__).Path(__file__).resolve().parent if hasattr(__import__(__name__), "Path") else None


def gmail_account() -> AccountSettings:
    return AccountSettings(
        id="biz",
        address="biz@publikgasan.com",
        provider="gmail",
        allowed_senders=(),
        low_risk_types=(),
    )


def naver_account() -> AccountSettings:
    return AccountSettings(
        id="worua19",
        address="worua19@naver.com",
        provider="naver",
        allowed_senders=(),
        low_risk_types=(),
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
            return ("OK", [b" ".join(self.messages.keys())])
        if command == "fetch":
            uid = args[0]
            return ("OK", [(uid, self.messages[uid])])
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


class FakeListResponse:
    """Gmail list API 응답(mock urlopen 응답)."""

    def __init__(self, messages: list[dict]):
        self._data = json_dumps({"messages": messages}).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class FakeFullResponse:
    """Gmail format=full API 응답."""

    def __init__(self, message_id: str, body: str = "hello"):
        raw = (
            f'{{"id": "{message_id}", "internalDate": "2026-12-28T00:00:00.000Z", '
            f'"labelIds": ["INBOX"], '
            f'"payload": {{'
            f'"headers": [{{"name": "From", "value": "sender@example.com"}}, '
            f'{{"name": "To", "value": "biz@publikgasan.com"}}, '
            f'{{"name": "Subject", "value": "test"}}, '
            f'{{"name": "Message-ID", "value": "<{message_id}>"}}], '
            f'"body": {{"partId": "", "data": "{body.encode().hex()}"}}'
            f"}}}}"
        )
        self._data = raw.encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


def json_dumps(value) -> str:
    import json
    return json.dumps(value, ensure_ascii=False)


class GatewayCacheTests(unittest.TestCase):
    def test_gmail_cache_hit_skips_format_full_and_counts_duplicate(self) -> None:
        """skip 제공 시 Gmail format=full 호출을 생략하고 duplicates를 1 증가시킨다."""
        account = gmail_account()
        gateway = GmailGateway(account, _FakeSecrets({"biz": "access-token"}))

        msg1_id = "msg-1"
        msg2_id = "msg-2"

        list_resp = FakeListResponse([
            {"id": msg1_id, "internalDate": "2026-12-28T00:00:00.000Z"},
            {"id": msg2_id, "internalDate": "2026-12-28T00:00:00.000Z"},
        ])
        full_resp_2 = FakeFullResponse(msg2_id)

        fetch_call_count = {"count": 0}

        def fake_urlopen(request, timeout=None):
            fetch_call_count["count"] += 1
            url = request.full_url
            if "?format=full" in url:
                # URL에서 message id 추출: /messages/{id}?format=full
                prefix = "/messages/"
                if prefix in url:
                    mid = url.split(prefix)[1].split("?")[0]
                    if mid == msg2_id:
                        return full_resp_2
                    raise AssertionError(f"예상치 못한 format=full 요청: {mid}")
                raise AssertionError(f"예상치 못한 format=full 요청: {url}")
            if "messages?q=is:unread" in url:
                return list_resp
            raise AssertionError(f"예상치 못한 urlopen 요청: {url}")

        gateway.set_seen_provider_ids({msg1_id})
        with patch("mailbot.gateway.urllib.request.urlopen", side_effect=fake_urlopen):
            messages = gateway.fetch_new(limit=10)

        self.assertEqual(fetch_call_count["count"], 2, "list API 1회 + format=full 1회(msg2)만 호출되어야 함")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].message_id, f"<{msg2_id}>")
        self.assertEqual(gateway.last_skipped_count, 1)

    def test_gmail_no_skip_fetches_all(self) -> None:
        """skip이 없으면 모든 message에 대해 format=full을 호출한다."""
        account = gmail_account()
        gateway = GmailGateway(account, _FakeSecrets({"biz": "access-token"}))

        msg1_id = "msg-a"
        msg2_id = "msg-b"

        list_resp = FakeListResponse([
            {"id": msg1_id, "internalDate": "2026-12-28T00:00:00.000Z"},
            {"id": msg2_id, "internalDate": "2026-12-28T00:00:00.000Z"},
        ])
        full_resp_a = FakeFullResponse(msg1_id)
        full_resp_b = FakeFullResponse(msg2_id)

        fetch_call_count = {"count": 0}

        def fake_urlopen(request, timeout=None):
            fetch_call_count["count"] += 1
            url = request.full_url
            if "?format=full" in url:
                body = (request.data or b"{}").decode("utf-8")
                data = json.loads(body)
                mid = data.get("id", "")
                return full_resp_a if mid == msg1_id else full_resp_b
            if "messages?q=is:unread" in url:
                return list_resp
            raise AssertionError(f"예상치 못한 urlopen 요청: {url}")

        gateway.set_seen_provider_ids(set())
        with patch("mailbot.gateway.urllib.request.urlopen", side_effect=fake_urlopen):
            messages = gateway.fetch_new(limit=10)

        self.assertEqual(fetch_call_count["count"], 3, "list API 1회 + format=full 2회")
        self.assertEqual(len(messages), 2)

    def test_naver_cache_hit_skips_body_peek_and_counts_duplicate(self) -> None:
        """skip 제공 시 Naver BODY.PEEK[] 호출을 생략하고 duplicates를 1 증가시킨다."""
        account = naver_account()
        gateway = NaverGateway(account, _FakeSecrets({"worua19": "app-password"}))

        uid1 = b"1"
        uid2 = b"2"

        raw1 = _raw_email(f"<naver-uid1@example.com>", "body1")
        raw2 = _raw_email(f"<naver-uid2@example.com>", "body2")

        fake = _FakeImap({uid1: raw1, uid2: raw2})

        with patch("mailbot.gateway.imaplib.IMAP4_SSL", return_value=fake):
            gateway.set_seen_provider_ids({uid1.decode()})
            messages = gateway.fetch_new(limit=10)

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].message_id, f"<naver-uid2@example.com>")
        self.assertEqual(gateway.last_skipped_count, 1)
        fetch_calls = [c for c in fake.calls if c[0] == "uid" and c[1] == "fetch"]
        self.assertEqual(len(fetch_calls), 1, "BODY.PEEK[]는 uid2에만 호출되어야 함")
        self.assertEqual(fetch_calls[0], ("uid", "fetch", (uid2, "(BODY.PEEK[])")))

    def test_naver_no_skip_fetches_all(self) -> None:
        """skip이 없으면 모든 UID에 대해 BODY.PEEK[]를 호출한다."""
        account = naver_account()
        gateway = NaverGateway(account, _FakeSecrets({"worua19": "app-password"}))

        uid1 = b"10"
        uid2 = b"20"
        uid3 = b"30"

        raw1 = _raw_email("<naver-10@example.com>", "body1")
        raw2 = _raw_email("<naver-20@example.com>", "body2")
        raw3 = _raw_email("<naver-30@example.com>", "body3")

        fake = _FakeImap({uid1: raw1, uid2: raw2, uid3: raw3})

        with patch("mailbot.gateway.imaplib.IMAP4_SSL", return_value=fake):
            gateway.set_seen_provider_ids(set())
            messages = gateway.fetch_new(limit=10)

        self.assertEqual(len(messages), 3)
        self.assertEqual(gateway.last_skipped_count, 0)
        fetch_calls = [c for c in fake.calls if c[0] == "uid" and c[1] == "fetch"]
        self.assertEqual(len(fetch_calls), 3, "모든 UID에 대해 BODY.PEEK[] 호출")

    def test_naver_cache_hit_with_fallback_id(self) -> None:
        """Message-ID가 없는 메일은 fallback ID로 캐시되지만 fetch는 생략된다."""
        account = naver_account()
        gateway = NaverGateway(account, _FakeSecrets({"worua19": "app-password"}))

        uid1 = b"100"
        uid2 = b"200"
        raw2 = _raw_email("<naver-200@example.com>", "body2")

        fake = _FakeImap({uid1: _raw_email(None, "body1"), uid2: raw2})

        with patch("mailbot.gateway.imaplib.IMAP4_SSL", return_value=fake):
            gateway.set_seen_provider_ids({uid1.decode()})
            messages = gateway.fetch_new(limit=10)

        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].message_id, f"<naver-200@example.com>")
        self.assertEqual(gateway.last_skipped_count, 1)
        fetch_calls = [c for c in fake.calls if c[0] == "uid" and c[1] == "fetch"]
        self.assertEqual(len(fetch_calls), 1)

    def test_gmail_cache_hit_preserves_other_messages(self) -> None:
        """캐시 적중 메일을 건너뛰어도 나머지 정상 메일은 모두 반환한다."""
        account = gmail_account()
        gateway = GmailGateway(account, _FakeSecrets({"biz": "access-token"}))

        msg_skipped = "skipped-msg"
        msg_kept_1 = "kept-1"
        msg_kept_2 = "kept-2"

        list_resp = FakeListResponse([
            {"id": msg_skipped, "internalDate": "2026-12-28T00:00:00.000Z"},
            {"id": msg_kept_1, "internalDate": "2026-12-28T00:00:00.000Z"},
            {"id": msg_kept_2, "internalDate": "2026-12-28T00:00:00.000Z"},
        ])

        fetch_call_count = {"count": 0}

        def fake_urlopen(request, timeout=None):
            fetch_call_count["count"] += 1
            url = request.full_url
            if "?format=full" in url:
                prefix = "/messages/"
                if prefix in url:
                    mid = url.split(prefix)[1].split("?")[0]
                    return FakeFullResponse(mid)
                raise AssertionError(f"예상치 못한 format=full 요청: {url}")
            if "messages?q=is:unread" in url:
                return list_resp
            raise AssertionError(f"예상치 못한 urlopen 요청: {url}")

        gateway.set_seen_provider_ids({msg_skipped})
        with patch("mailbot.gateway.urllib.request.urlopen", side_effect=fake_urlopen):
            messages = gateway.fetch_new(limit=10)

        self.assertEqual(fetch_call_count["count"], 3, "list 1회 + format=full 2회(kept 2건)")
        self.assertEqual(len(messages), 2)
        self.assertEqual(gateway.last_skipped_count, 1)
        returned_ids = {m.message_id for m in messages}
        self.assertIn(f"<{msg_kept_1}>", returned_ids)
        self.assertIn(f"<{msg_kept_2}>", returned_ids)
        self.assertNotIn(f"<{msg_skipped}>", returned_ids)


if __name__ == "__main__":
    unittest.main()
