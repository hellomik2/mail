from __future__ import annotations

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path

from mailbot.cli import main
from mailbot.classify import classify
from mailbot.draft import (
    STATUS_APPROVED,
    STATUS_CANCELLED,
    STATUS_COPIED,
    STATUS_DRAFT,
    approve_draft as approve_draft_record,
    cancel_draft as cancel_draft_record,
    copy_draft,
    create_draft,
    load_draft_policy,
)
from mailbot.draft_quota import active_counts, ensure_schema
from mailbot.model import AttachmentInfo
from mailbot.storage import connect

from helpers import make_account, make_message

POLICY_PATH = Path(__file__).resolve().parents[1] / "config" / "draft_policy.json"


class DraftTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.connection = connect(Path(self.tempdir.name) / "draft.db")
        self.addCleanup(self.connection.close)
        ensure_schema(self.connection)
        self.account = make_account()
        self.policy = load_draft_policy(POLICY_PATH)
        self.date = "2026-12-22"

    def _work_message(self, message_id: str, subject: str = "홈페이지 리뉴얼 제작 요청"):
        message = make_message(
            subject,
            "홈페이지 리뉴얼 제작을 시작합니다. 화면과 메뉴 범위를 알려주세요.",
            message_id=message_id,
        )
        return message, classify(message, self.account)

    def _create(self, message, result):
        return create_draft(
            self.connection,
            self.account,
            message,
            result,
            self.policy,
            usage_date_value=self.date,
        )

    def test_work_request_draft_is_generated(self) -> None:
        message, result = self._work_message("<draft-1@example.com>")
        self.assertTrue(result.draft_eligible)

        outcome = self._create(message, result)
        self.assertTrue(outcome.allowed, outcome.reasons)
        draft = outcome.draft
        self.assertIsNotNone(draft)
        self.assertEqual(draft.status, STATUS_DRAFT)
        self.assertIn("안녕하세요", draft.text)
        self.assertIn("보내주신", draft.text)
        self.assertIn("감사합니다", draft.text)
        self.assertTrue(draft.evidence)
        self.assertTrue(all(check.passed for check in draft.checks))
        self.assertIsNotNone(draft.reservation_id)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (1, 1))
        for term in self.policy.forbidden_terms:
            self.assertNotIn(term, draft.text)

    def test_template_is_deterministic_and_idempotent(self) -> None:
        message, result = self._work_message("<draft-2@example.com>")
        first = self._create(message, result)
        second = self._create(message, result)

        self.assertTrue(first.allowed, first.reasons)
        self.assertTrue(second.allowed, second.reasons)
        self.assertEqual(first.draft.template_name, second.draft.template_name)
        self.assertEqual(first.draft.text, second.draft.text)
        self.assertEqual(first.draft.reservation_id, second.draft.reservation_id)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (1, 1))

    def test_info_and_schedule_are_blocked(self) -> None:
        info_message = make_message(
            "진행 현황 공유",
            "진행 현황을 공유드립니다. 참고 바랍니다.",
            message_id="<draft-info@example.com>",
        )
        info_result = classify(info_message, self.account)
        self.assertEqual(info_result.subtype, "정보 공유(확인만)")
        info_outcome = self._create(info_message, info_result)
        self.assertFalse(info_outcome.allowed)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

        schedule_message = make_message(
            "방문 일정 확인",
            "방문 일정을 확인 부탁드립니다. 언제 가능한가요?",
            message_id="<draft-schedule@example.com>",
        )
        schedule_result = classify(schedule_message, self.account)
        self.assertEqual(schedule_result.subtype, "일정 확인")
        schedule_outcome = self._create(schedule_message, schedule_result)
        self.assertFalse(schedule_outcome.allowed)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_quote_is_blocked(self) -> None:
        message = make_message(
            "리뉴얼 견적 요청",
            "홈페이지 리뉴얼 견적 요청입니다. 비용과 일정을 알려주세요.",
            message_id="<draft-quote@example.com>",
        )
        result = classify(message, self.account)
        self.assertFalse(result.draft_eligible)

        outcome = self._create(message, result)
        self.assertFalse(outcome.allowed)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))
        self.assertTrue(any("고위험" in reason for reason in outcome.reasons))

    def test_attachment_is_blocked(self) -> None:
        message = make_message(
            "첨부 서류 확인",
            "첨부한 서류를 확인해 주세요.",
            attachments=(AttachmentInfo("서류.pdf", ".pdf"),),
            message_id="<draft-attachment@example.com>",
        )
        result = classify(message, self.account)
        self.assertFalse(result.draft_eligible)

        outcome = self._create(message, result)
        self.assertFalse(outcome.allowed)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_unlisted_sender_is_blocked(self) -> None:
        account = make_account(allowed=("other@example.com",))
        message = make_message(
            "홈페이지 제작 요청",
            "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
            message_id="<draft-sender@example.com>",
        )
        result = classify(message, account)
        self.assertFalse(result.draft_eligible)

        outcome = create_draft(
            self.connection,
            account,
            message,
            result,
            self.policy,
            usage_date_value=self.date,
        )
        self.assertFalse(outcome.allowed)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_quota_cap_blocks_without_new_reservation(self) -> None:
        for index in range(5):
            message, result = self._work_message(f"<draft-cap-{index}@example.com>")
            outcome = self._create(message, result)
            self.assertTrue(outcome.allowed, outcome.reasons)

        message, result = self._work_message("<draft-cap-5@example.com>")
        outcome = self._create(message, result)
        self.assertFalse(outcome.allowed)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (5, 5))

    def test_blocked_draft_rolls_back_reservation(self) -> None:
        short_policy = replace(self.policy, max_draft_chars=10)
        message, result = self._work_message("<draft-rollback@example.com>")
        outcome = create_draft(
            self.connection,
            self.account,
            message,
            result,
            short_policy,
            usage_date_value=self.date,
        )
        self.assertFalse(outcome.allowed)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_forbidden_amount_in_template_blocks_and_rolls_back(self) -> None:
        bad_template = replace(
            self.policy.templates["작업 필요"][0],
            next_action="작업 범위는 3억 원이에요.",
        )
        bad_policy = replace(
            self.policy,
            templates={"작업 필요": (bad_template,), "답장 필요": ()},
        )
        message, result = self._work_message("<draft-amount@example.com>")
        outcome = create_draft(
            self.connection,
            self.account,
            message,
            result,
            bad_policy,
            usage_date_value=self.date,
        )
        self.assertFalse(outcome.allowed)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_copy_approve_cancel_status(self) -> None:
        message, result = self._work_message("<draft-status@example.com>")
        outcome = self._create(message, result)
        self.assertTrue(outcome.allowed, outcome.reasons)
        draft = outcome.draft

        copied = copy_draft(draft)
        self.assertEqual(copied.status, STATUS_COPIED)
        self.assertEqual(copied.text, draft.text)

        approved = approve_draft_record(self.connection, copied)
        self.assertEqual(approved.status, STATUS_APPROVED)
        row = self.connection.execute(
            "SELECT status FROM draft_reservations WHERE id = ?",
            (approved.reservation_id,),
        ).fetchone()
        self.assertEqual(row["status"], "approved")
        self.assertEqual(active_counts(self.connection, "biz", self.date), (1, 1))

        cancelled = cancel_draft_record(self.connection, approved)
        self.assertEqual(cancelled.status, STATUS_CANCELLED)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

        again = approve_draft_record(self.connection, cancelled)
        self.assertEqual(again.status, STATUS_CANCELLED)

    def test_ad_inquiry_can_become_draft(self) -> None:
        message = make_message(
            "광고 협업 문의",
            "홈페이지 광고 협업을 문의드립니다. 제안 범위와 일정을 알려주세요.",
            message_id="<draft-ad-inquiry@example.com>",
        )
        result = classify(message, self.account)
        self.assertNotEqual(result.category, "광고성·스팸")
        self.assertTrue(result.draft_eligible)

        outcome = self._create(message, result)
        self.assertTrue(outcome.allowed, outcome.reasons)
        self.assertIn("광고", outcome.draft.text)

    def test_cli_draft_file(self) -> None:
        db_path = Path(self.tempdir.name) / "cli.db"
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(
                [
                    "draft-file",
                    "sample/smoke/work-request.eml",
                    "--config",
                    "sample/smoke_settings.json",
                    "--policy",
                    str(POLICY_PATH),
                    "--db",
                    str(db_path),
                ]
            )
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("[초안]", text)
        self.assertIn("자동 발송은 하지 않아요", text)

    def test_cli_blocked_quote(self) -> None:
        db_path = Path(self.tempdir.name) / "cli-blocked.db"
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(
                [
                    "draft-file",
                    "sample/smoke/quote-request.eml",
                    "--config",
                    "sample/smoke_settings.json",
                    "--policy",
                    str(POLICY_PATH),
                    "--db",
                    str(db_path),
                ]
            )
        self.assertEqual(code, 3)
        self.assertIn("초안 보류", output.getvalue())

    def test_cli_cancel_hides_draft_body(self) -> None:
        db_path = Path(self.tempdir.name) / "cli-cancel.db"
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(
                [
                    "draft-file",
                    "sample/smoke/work-request.eml",
                    "--config",
                    "sample/smoke_settings.json",
                    "--policy",
                    str(POLICY_PATH),
                    "--db",
                    str(db_path),
                    "--cancel",
                ]
            )
        self.assertEqual(code, 0)
        text = output.getvalue()
        self.assertIn("취소", text)
        self.assertNotIn("보내주신", text)

    def test_cli_approve_and_cancel_conflict(self) -> None:
        db_path = Path(self.tempdir.name) / "cli-conflict.db"
        output = io.StringIO()
        error = io.StringIO()
        with redirect_stdout(output), redirect_stderr(error):
            code = main(
                [
                    "draft-file",
                    "sample/smoke/work-request.eml",
                    "--config",
                    "sample/smoke_settings.json",
                    "--policy",
                    str(POLICY_PATH),
                    "--db",
                    str(db_path),
                    "--approve",
                    "--cancel",
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("함께 쓸 수 없어요", error.getvalue())

    def test_cli_unknown_recipient_requires_account(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "unknown.eml"
            path.write_text(
                "From: client@example.com\n"
                "To: nobody@example.com\n"
                "Subject: 질문\n"
                "Message-ID: <unknown@example.com>\n"
                "\n"
                "본문입니다.\n",
                encoding="utf-8",
            )
            error = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(error):
                code = main(
                    [
                        "classify-file",
                        str(path),
                        "--config",
                        "sample/smoke_settings.json",
                    ]
                )
        self.assertEqual(code, 2)
        self.assertIn("계정", error.getvalue())

    def test_subject_is_masked_and_signature_appended(self) -> None:
        policy = replace(self.policy, signature="고객지원팀 드림")
        message = make_message(
            "홈페이지 리뉴얼 제작 요청 010-1234-5678",
            "홈페이지 리뉴얼 제작을 시작합니다. 화면과 메뉴 범위를 알려주세요.",
            message_id="<draft-signature@example.com>",
        )
        result = classify(message, self.account)
        outcome = create_draft(
            self.connection,
            self.account,
            message,
            result,
            policy,
            usage_date_value=self.date,
        )
        self.assertTrue(outcome.allowed, outcome.reasons)
        self.assertNotIn("010-1234-5678", outcome.draft.text)
        self.assertIn("010-****-****", outcome.draft.text)
        self.assertIn("고객지원팀 드림", outcome.draft.text)


if __name__ == "__main__":
    unittest.main()