from __future__ import annotations

import base64
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from helpers import make_message, write_config

from mailbot import collector
from mailbot.config import load_settings
from mailbot.storage import (
    body_status,
    connect,
    get_body,
    init_db,
    purge_expired_bodies,
    store_body,
)


class FakeCrypto:
    def protect(self, plaintext: bytes) -> bytes:
        return b"ENC:" + base64.b64encode(plaintext)

    def unprotect(self, ciphertext: bytes) -> bytes:
        if not ciphertext.startswith(b"ENC:"):
            raise ValueError("not a fake ciphertext")
        return base64.b64decode(ciphertext[4:])


class XorCrypto:
    def protect(self, data: bytes) -> bytes:
        return bytes(byte ^ 0x5A for byte in data)

    def unprotect(self, data: bytes) -> bytes:
        return bytes(byte ^ 0x5A for byte in data)


class FakeGateway:
    def __init__(self, messages):
        self._messages = messages

    def fetch_new(self, limit):
        return self._messages[:limit]


class StorageBodyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = __import__("tempfile").TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "test.db"
        self.connection = connect(self.db_path)
        init_db(self.connection)

    def tearDown(self) -> None:
        self.connection.close()
        self.tmp.cleanup()

    def test_store_and_get_roundtrip(self) -> None:
        expires = store_body(
            self.connection,
            "biz",
            "<roundtrip@example.com>",
            "정리된 텍스트 본문",
            30,
            crypto=FakeCrypto(),
        )
        self.assertGreater(len(expires), 0)
        self.assertEqual(body_status(self.connection, "biz", "<roundtrip@example.com>"), "ready")
        self.assertEqual(
            get_body(
                self.connection,
                "biz",
                "<roundtrip@example.com>",
                crypto=FakeCrypto(),
            ),
            "정리된 텍스트 본문",
        )

    def test_expired_body_is_marked_expired(self) -> None:
        old = datetime(2026, 1, 1, tzinfo=timezone.utc)
        store_body(
            self.connection,
            "biz",
            "<expired@example.com>",
            "만료 본문",
            1,
            crypto=FakeCrypto(),
            now=old,
        )
        self.assertIsNone(
            get_body(
                self.connection,
                "biz",
                "<expired@example.com>",
                crypto=FakeCrypto(),
                now=old + timedelta(days=2),
            )
        )
        self.assertEqual(
            body_status(
                self.connection,
                "biz",
                "<expired@example.com>",
                now=old + timedelta(days=2),
            ),
            "expired",
        )
        row = self.connection.execute(
            "SELECT ciphertext, status FROM message_bodies WHERE message_id = ?",
            ("<expired@example.com>",),
        ).fetchone()
        self.assertIsNone(row["ciphertext"])
        self.assertEqual(row["status"], "expired")

    def test_purge_expired_bodies(self) -> None:
        old = datetime(2026, 1, 1, tzinfo=timezone.utc)
        store_body(
            self.connection,
            "biz",
            "<old@example.com>",
            "오래된 본문",
            1,
            crypto=FakeCrypto(),
            now=old,
        )
        store_body(
            self.connection,
            "biz",
            "<new@example.com>",
            "새 본문",
            30,
            crypto=FakeCrypto(),
            now=old,
        )
        purged = purge_expired_bodies(self.connection, now=old + timedelta(days=2))
        self.assertEqual(purged, 1)
        self.assertEqual(
            body_status(
                self.connection,
                "biz",
                "<old@example.com>",
                now=old + timedelta(days=2),
            ),
            "expired",
        )
        self.assertEqual(
            body_status(
                self.connection,
                "biz",
                "<new@example.com>",
                now=old + timedelta(days=2),
            ),
            "ready",
        )

    def test_ciphertext_is_not_plaintext(self) -> None:
        plaintext = "평문으로 남으면 안 되는 본문"
        store_body(
            self.connection,
            "biz",
            "<xor@example.com>",
            plaintext,
            30,
            crypto=XorCrypto(),
        )
        row = self.connection.execute(
            "SELECT ciphertext FROM message_bodies WHERE message_id = ?",
            ("<xor@example.com>",),
        ).fetchone()
        self.assertNotIn(plaintext.encode("utf-8"), bytes(row["ciphertext"]))

    def test_existing_message_row_survives_init_db(self) -> None:
        from mailbot.model import ClassificationResult
        from mailbot.storage import record_message

        message = make_message("기존 메일", "기존 본문")
        result = ClassificationResult(
            message_id=message.message_id,
            account="biz",
            sender=message.sender,
            subject=message.subject,
            category="확인 필요",
            reason="기존 행",
            confidence=0.7,
            subtype="정보 공유(확인만)",
            action="정보 확인",
        )
        record_message(self.connection, message, result, "2026-12-23T00:00:00+00:00")
        self.connection.close()
        self.connection = connect(self.db_path)
        init_db(self.connection)
        row = self.connection.execute(
            "SELECT subject FROM messages WHERE message_id = ?",
            (message.message_id,),
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["subject"], "기존 메일")


class CollectorBodyTests(unittest.TestCase):
    def test_collect_stores_encrypted_body(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = write_config(
                Path(tmp) / "settings.json",
                [
                    {
                        "id": "biz",
                        "address": "biz@publikgasan.com",
                        "provider": "gmail",
                        "allowed_senders": ["client@example.com"],
                        "low_risk_types": ["정보 공유(확인만)", "일정 확인"],
                        "draft_subtypes": ["답변 필요(초안 대상)"],
                    }
                ],
            )
            settings = load_settings(settings_path)
            connection = connect(settings.paths["db"])
            init_db(connection)
            message = make_message(
                "홈페이지 제작 요청",
                "홈페이지 제작을 진행해 주세요. 범위와 일정을 알려주세요.",
                sender="client@example.com",
                account="biz",
            )
            gateway = FakeGateway([message])
            try:
                with patch.object(collector, "build_gateway", return_value=gateway):
                    outcome = collector.run_once(
                        settings,
                        connection,
                        secrets=None,
                        body_crypto=FakeCrypto(),
                    )
                self.assertEqual(len(outcome.processed), 1)
                self.assertEqual(
                    body_status(
                        connection, "biz", message.message_id
                    ),
                    "ready",
                )
                self.assertEqual(
                    get_body(
                        connection,
                        "biz",
                        message.message_id,
                        crypto=FakeCrypto(),
                    ),
                    message.body_text,
                )
            finally:
                connection.close()

    def test_collect_purges_expired_bodies(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings_path = write_config(
                Path(tmp) / "settings.json",
                [
                    {
                        "id": "biz",
                        "address": "biz@publikgasan.com",
                        "provider": "gmail",
                        "allowed_senders": ["client@example.com"],
                        "low_risk_types": ["정보 공유(확인만)", "일정 확인"],
                        "draft_subtypes": ["답변 필요(초안 대상)"],
                    }
                ],
            )
            settings = load_settings(settings_path)
            connection = connect(settings.paths["db"])
            init_db(connection)
            old = datetime(2026, 1, 1, tzinfo=timezone.utc)
            store_body(
                connection,
                "biz",
                "<old@example.com>",
                "오래된 본문",
                1,
                crypto=FakeCrypto(),
                now=old,
            )
            try:
                with patch.object(collector, "build_gateway", return_value=FakeGateway([])):
                    collector.run_once(
                        settings,
                        connection,
                        secrets=None,
                        body_crypto=FakeCrypto(),
                    )
                self.assertEqual(
                    body_status(connection, "biz", "<old@example.com>"), "expired"
                )
            finally:
                connection.close()


if __name__ == "__main__":
    unittest.main()