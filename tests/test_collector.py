from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mailbot.classify import classify
from mailbot.collector import run_once
from mailbot.config import load_settings
from mailbot.gateway import AuthError, TransientError
from mailbot.storage import connect, init_db, is_done, mark_failure, record_message
from mailbot.secrets import CredentialError, SecretStore

from helpers import make_account, make_message, write_config


class FakeGateway:
    account_id = "biz"

    def __init__(self, messages):
        self.messages = list(messages)

    def fetch_new(self, limit, since=None):
        return list(self.messages)[:limit]


class AuthFailingGateway(FakeGateway):
    def fetch_new(self, limit, since=None):
        raise AuthError("authentication expired")


class CredentialErrorGateway(FakeGateway):
    def fetch_new(self, limit, since=None):
        raise CredentialError("missing credential")


def _table_rows(connection, name: str) -> int:
    exists = connection.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()[0]
    if not exists:
        return 0
    return connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]


class CollectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        self.config = write_config(
            self.root / "settings.json",
            [
                {
                    "id": "biz",
                    "address": "biz@publikgasan.com",
                    "provider": "gmail",
                    "allowed_senders": ["client@example.com"],
                    "low_risk_types": ["정보 공유(확인만)", "일정 확인"],
                    "draft_subtypes": ["답변 필요(초안 대상)"],
                },
                {
                    "id": "worua19",
                    "address": "worua19@naver.com",
                    "provider": "naver",
                    "allowed_senders": ["client@example.com"],
                    "low_risk_types": ["정보 공유(확인만)", "일정 확인"],
                    "draft_subtypes": ["답변 필요(초안 대상)"],
                },
            ],
        )
        self.settings = load_settings(self.config)
        self.db = self.root / "mailbot.db"

    def _patch_gateways(self, gateways):
        from unittest.mock import patch

        def builder(account, secrets):
            return gateways[account.id]

        return patch("mailbot.collector.build_gateway", side_effect=builder)

    def test_collect_classify_and_dedupe(self) -> None:
        messages = [
            make_message(
                "홈페이지 제작 요청",
                "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
                message_id="<one@example.com>",
            ),
            make_message(
                "방문 일정 확인",
                "방문 일정을 확인 부탁드립니다. 언제 가능한가요?",
                message_id="<two@example.com>",
            ),
        ]
        gateways = {
            "biz": FakeGateway(messages),
            "worua19": FakeGateway([]),
        }
        connection = connect(self.db)
        try:
            with self._patch_gateways(gateways):
                first = run_once(self.settings, connection, SecretStore())
                self.assertEqual(len(first.processed), 2)
                self.assertEqual(first.duplicates, 0)

                second = run_once(self.settings, connection, SecretStore())
                self.assertEqual(second.processed, [])
                self.assertEqual(second.duplicates, 2)
        finally:
            connection.close()

        connection = connect(self.db)
        try:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 2)
            self.assertTrue(is_done(connection, "biz", "<one@example.com>"))
        finally:
            connection.close()

    def test_draft_candidate_flag_reports_without_reserving(self) -> None:
        messages = [
            make_message(
                "홈페이지 리뉴얼 제작 요청",
                "홈페이지 리뉴얼 제작을 시작합니다. 화면과 메뉴 범위를 알려주세요.",
                message_id="<cand@example.com>",
            )
        ]
        gateways = {"biz": FakeGateway(messages), "worua19": FakeGateway([])}
        connection = connect(self.db)
        try:
            with self._patch_gateways(gateways):
                outcome = run_once(
                    self.settings, connection, SecretStore(), draft_candidates=True
                )

            self.assertEqual(len(outcome.draft_candidates), 1)
            item = outcome.draft_candidates[0]
            self.assertTrue(item.allowed, item.reasons)
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = 'drafts'"
                ).fetchone()[0],
                0,
            )
            self.assertEqual(_table_rows(connection, "draft_reservations"), 0)
        finally:
            connection.close()

    def test_draft_candidate_off_keeps_outcome_clean(self) -> None:
        messages = [
            make_message(
                "홈페이지 리뉴얼 제작 요청",
                "홈페이지 리뉴얼 제작을 시작합니다. 화면과 메뉴 범위를 알려주세요.",
                message_id="<nocand@example.com>",
            )
        ]
        gateways = {"biz": FakeGateway(messages), "worua19": FakeGateway([])}
        connection = connect(self.db)
        try:
            with self._patch_gateways(gateways):
                outcome = run_once(self.settings, connection, SecretStore())

            self.assertEqual(outcome.draft_candidates, [])
            self.assertEqual(_table_rows(connection, "draft_reservations"), 0)
        finally:
            connection.close()

    def test_same_message_id_on_different_accounts_is_not_duplicate(self) -> None:
        shared_id = "<same@example.com>"
        messages = [
            make_message(
                "홈페이지 제작 요청",
                "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
                message_id=shared_id,
                account="biz",
                recipients=("biz@publikgasan.com",),
            ),
            make_message(
                "홈페이지 제작 요청",
                "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
                message_id=shared_id,
                account="worua19",
                recipients=("worua19@naver.com",),
            ),
        ]
        gateways = {
            "biz": FakeGateway([messages[0]]),
            "worua19": FakeGateway([messages[1]]),
        }
        connection = connect(self.db)
        try:
            with self._patch_gateways(gateways):
                first = run_once(self.settings, connection, SecretStore())
                self.assertEqual(len(first.processed), 2)
                self.assertEqual(first.duplicates, 0)
                self.assertEqual(first.account_counts["biz"]["processed"], 1)
                self.assertEqual(first.account_counts["worua19"]["processed"], 1)

                second = run_once(self.settings, connection, SecretStore())
                self.assertEqual(second.processed, [])
                self.assertEqual(second.duplicates, 2)
                self.assertEqual(second.account_counts["biz"]["duplicates"], 1)
                self.assertEqual(second.account_counts["worua19"]["duplicates"], 1)

            self.assertEqual(connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 2)
            self.assertTrue(is_done(connection, "biz", shared_id))
            self.assertTrue(is_done(connection, "worua19", shared_id))
        finally:
            connection.close()

    def test_migration_preserves_rows_and_allows_composite_key(self) -> None:
        connection = connect(self.db)
        try:
            connection.executescript(
                """
                CREATE TABLE messages (
                    message_id TEXT PRIMARY KEY,
                    account TEXT NOT NULL,
                    sender TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    category TEXT NOT NULL,
                    subtype TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL,
                    confidence REAL NOT NULL,
                    high_risk_reasons TEXT NOT NULL DEFAULT '[]',
                    draft_eligible INTEGER NOT NULL,
                    draft_block_reasons TEXT NOT NULL DEFAULT '[]',
                    attachment_flag TEXT NOT NULL DEFAULT '',
                    visibility TEXT NOT NULL,
                    retryable INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    processed_at TEXT NOT NULL
                );
                CREATE INDEX idx_messages_account_received ON messages (account, received_at);
                """
            )
            connection.execute(
                """
                INSERT INTO messages (
                    message_id, account, sender, subject, received_at, category, subtype,
                    reason, confidence, high_risk_reasons, draft_eligible, draft_block_reasons,
                    attachment_flag, visibility, retryable, status, processed_at
                ) VALUES (?, ?, ?, ?, ?, '보통', '', '테스트', 0.5, '[]', 0, '[]', '', 'notify', 0, 'processed', ?)
                """,
                (
                    "<old@example.com>",
                    "biz",
                    "sender@example.com",
                    "기존 메일",
                    "2026-12-22T00:00:00+00:00",
                    "2026-12-22T00:00:00+00:00",
                ),
            )
            connection.commit()

            init_db(connection)
            primary_keys = [
                row["name"]
                for row in connection.execute("PRAGMA table_info(messages)").fetchall()
                if row["pk"]
            ]
            self.assertEqual(primary_keys, ["account", "message_id"])
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 1)

            message = make_message(
                "새 계정 같은 ID",
                "같은 메시지 ID라도 계정이 다르면 별개예요.",
                message_id="<old@example.com>",
                account="worua19",
                recipients=("worua19@naver.com",),
            )
            result = classify(message, self.settings.account("worua19"))
            record_message(connection, message, result, "2026-12-22T01:00:00+00:00")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0], 2)
            self.assertTrue(is_done(connection, "worua19", "<old@example.com>"))
        finally:
            connection.close()

    def test_partial_failure_is_counted_per_account(self) -> None:
        messages = [
            make_message(
                "홈페이지 제작 요청",
                "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
                message_id="<good@example.com>",
            ),
            make_message(
                "실패할 요청",
                "이 메시지는 기록 단계에서 실패해요.",
                message_id="<fail@example.com>",
            ),
        ]
        gateways = {"biz": FakeGateway(messages), "worua19": FakeGateway([])}
        original_record = record_message

        def flaky_record(connection, message, result, processed_at):
            if message.message_id == "<fail@example.com>":
                raise TransientError("simulated failure")
            return original_record(connection, message, result, processed_at)

        connection = connect(self.db)
        try:
            with self._patch_gateways(gateways), patch(
                "mailbot.collector.record_message",
                side_effect=flaky_record,
            ):
                outcome = run_once(self.settings, connection, SecretStore())

            self.assertEqual(len(outcome.processed), 1)
            self.assertEqual(outcome.account_counts["biz"]["processed"], 1)
            self.assertEqual(outcome.account_counts["biz"]["failures"], 1)
            row = connection.execute(
                "SELECT status, retryable FROM messages WHERE account = 'biz' AND message_id = ?",
                ("<fail@example.com>",),
            ).fetchone()
            self.assertEqual(row["status"], "failed")
            self.assertEqual(int(row["retryable"]), 1)
        finally:
            connection.close()

    def test_auth_failure_stops_only_that_account(self) -> None:
        messages = [
            make_message(
                "홈페이지 제작 요청",
                "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
                account="worua19",
                recipients=("worua19@naver.com",),
                message_id="<naver-1@example.com>",
            )
        ]
        gateways = {
            "biz": AuthFailingGateway([]),
            "worua19": FakeGateway(messages),
        }
        connection = connect(self.db)
        try:
            with self._patch_gateways(gateways):
                outcome = run_once(self.settings, connection, SecretStore())
            self.assertEqual(outcome.account_status["biz"], "auth_stopped")
            self.assertEqual(outcome.account_status["worua19"], "ok")
            self.assertEqual(len(outcome.processed), 1)
        finally:
            connection.close()

    def test_credential_failure_stops_only_that_account(self) -> None:
        messages = [
            make_message(
                "홈페이지 제작 요청",
                "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
                account="worua19",
                recipients=("worua19@naver.com",),
                message_id="<naver-1@example.com>",
            )
        ]
        gateways = {
            "biz": CredentialErrorGateway([]),
            "worua19": FakeGateway(messages),
        }
        connection = connect(self.db)
        try:
            with self._patch_gateways(gateways):
                outcome = run_once(self.settings, connection, SecretStore())
            self.assertEqual(outcome.account_status["biz"], "auth_stopped")
            self.assertEqual(outcome.account_status["worua19"], "ok")
            self.assertEqual(len(outcome.processed), 1)
        finally:
            connection.close()

    def test_permanent_failure_is_not_retried(self) -> None:
        connection = connect(self.db)
        try:
            init_db(connection)
            message = make_message("테스트", "테스트 본문", message_id="<fail@example.com>")
            mark_failure(connection, message, "ValueError", "boom", "2026-12-22T00:00:00+00:00", retryable=False)
            self.assertTrue(is_done(connection, "biz", "<fail@example.com>"))

            mark_failure(connection, message, "TimeoutError", "later", "2026-12-22T00:00:01+00:00", retryable=True)
            self.assertFalse(is_done(connection, "biz", "<fail@example.com>"))
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
