from __future__ import annotations

import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from mailbot.classify import classify
from mailbot.classify import classify
from mailbot.draft_candidate import decide_draft_candidate, preview_draft_candidate
from mailbot.draft_quota import (
    QuotaLimits,
    active_counts,
    cancel_draft,
    ensure_schema,
    reserve_candidate,
    usage_date,
)
from mailbot.model import AttachmentInfo
from mailbot.storage import connect

from helpers import make_account, make_message


class DraftCandidateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.connection = connect(Path(self.tempdir.name) / "candidate.db")
        self.addCleanup(self.connection.close)
        ensure_schema(self.connection)
        self.account = make_account()
        self.date = "2026-12-22"

    def _work_result(self, message_id: str, sender: str = "client@example.com", account=None):
        account = account or self.account
        message = make_message(
            "홈페이지 리뉴얼 제작 요청",
            "홈페이지 리뉴얼 제작을 시작합니다. 화면과 메뉴 범위를 알려주세요.",
            sender=sender,
            message_id=message_id,
        )
        return classify(message, account)

    def test_unlisted_sender_in_draft_subtype_does_not_add_low_risk_reason(self) -> None:
        account = make_account(allowed=("other@example.com",))
        message = make_message(
            "홈페이지 제작 요청",
            "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
        )
        result = classify(message, account)
        self.assertIn(result.subtype, account.draft_subtypes)
        self.assertFalse(result.draft_eligible)

        decision = decide_draft_candidate(self.connection, account, result, self.date)
        self.assertFalse(decision.allowed)
        self.assertIn("허용 수신자 목록에 없음", decision.reasons)
        self.assertNotIn("저위험 유형이 아님", decision.reasons)

    def test_info_is_low_risk_but_not_draft(self) -> None:
        message = make_message("진행 현황 공유", "진행 현황을 공유드립니다. 참고 바랍니다.")
        result = classify(message, self.account)
        self.assertEqual(result.category, "확인 필요")
        self.assertEqual(result.subtype, "정보 공유(확인만)")
        self.assertFalse(result.draft_eligible)

        decision = decide_draft_candidate(self.connection, self.account, result, self.date)
        self.assertFalse(decision.allowed)
        self.assertIn("저위험이지만 초안 대상이 아님", decision.reasons)
        self.assertIn("정보 공유는 확인만", decision.reasons)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_schedule_confirmation_is_not_draft(self) -> None:
        message = make_message(
            "방문 일정 확인",
            "방문 일정을 확인 부탁드립니다. 언제 가능한가요?",
        )
        result = classify(message, self.account)
        self.assertEqual(result.category, "답장 필요")
        self.assertEqual(result.subtype, "일정 확인")
        self.assertFalse(result.draft_eligible)

        decision = decide_draft_candidate(self.connection, self.account, result, self.date)
        self.assertFalse(decision.allowed)
        self.assertIn("저위험이지만 초안 대상이 아님", decision.reasons)
        self.assertIn("일정 확인은 초안 없음", decision.reasons)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_work_request_is_candidate_and_reserves_once(self) -> None:
        result = self._work_result("<biz-0@example.com>")
        self.assertTrue(result.draft_eligible)

        first = decide_draft_candidate(self.connection, self.account, result, self.date)
        self.assertTrue(first.allowed, first.reasons)
        self.assertIsNotNone(first.reservation_id)
        self.assertEqual((first.account_active, first.total_active), (1, 1))

        second = decide_draft_candidate(self.connection, self.account, result, self.date)
        self.assertTrue(second.allowed, second.reasons)
        self.assertTrue(second.idempotent)
        self.assertEqual(second.reservation_id, first.reservation_id)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (1, 1))

    def test_preview_does_not_reserve(self) -> None:
        result = self._work_result("<biz-preview@example.com>")
        preview = preview_draft_candidate(self.connection, self.account, result, self.date)

        self.assertTrue(preview.allowed, preview.reasons)
        self.assertIsNone(preview.reservation_id)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_preview_counts_pending_and_blocks_at_cap(self) -> None:
        first = self._work_result("<biz-pending-1@example.com>")
        second = self._work_result("<biz-pending-2@example.com>")
        limits = QuotaLimits(per_account=1, total=10)

        first_preview = preview_draft_candidate(
            self.connection, self.account, first, self.date, limits=limits
        )
        second_preview = preview_draft_candidate(
            self.connection,
            self.account,
            second,
            self.date,
            limits=limits,
            pending=(("biz", first.message_id),),
        )

        self.assertTrue(first_preview.allowed, first_preview.reasons)
        self.assertFalse(second_preview.allowed, second_preview.reasons)
        self.assertIn("계정 상한 1 도달", second_preview.reasons)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_preview_matches_decide_counts_after_reservation(self) -> None:
        result = self._work_result("<biz-match@example.com>")
        decision = decide_draft_candidate(self.connection, self.account, result, self.date)
        preview = preview_draft_candidate(self.connection, self.account, result, self.date)

        self.assertEqual(preview.reasons, decision.reasons)
        self.assertEqual(preview.allowed, decision.allowed)
        self.assertEqual(
            (preview.account_active, preview.total_active),
            (decision.account_active, decision.total_active),
        )
        self.assertIsNotNone(decision.reservation_id)

    def test_account_cap_blocks_candidate(self) -> None:
        for index in range(5):
            result = self._work_result(f"<biz-{index}@example.com>")
            decision = decide_draft_candidate(self.connection, self.account, result, self.date)
            self.assertTrue(decision.allowed, decision.reasons)

        result = self._work_result("<biz-5@example.com>")
        decision = decide_draft_candidate(self.connection, self.account, result, self.date)
        self.assertFalse(decision.allowed)
        self.assertIn("계정 상한 5 도달", decision.reasons)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (5, 5))

    def test_total_cap_blocks_candidate(self) -> None:
        worua_account = make_account(account_id="worua19")
        for index in range(5):
            result = self._work_result(f"<biz-{index}@example.com>")
            decision = decide_draft_candidate(self.connection, self.account, result, self.date)
            self.assertTrue(decision.allowed, decision.reasons)

        for index in range(5):
            result = self._work_result(f"<worua19-{index}@example.com>", account=worua_account)
            decision = decide_draft_candidate(self.connection, worua_account, result, self.date)
            self.assertTrue(decision.allowed, decision.reasons)

        result = self._work_result("<worua19-5@example.com>", account=worua_account)
        decision = decide_draft_candidate(self.connection, worua_account, result, self.date)
        self.assertFalse(decision.allowed)
        self.assertIn("전체 상한 10 도달", decision.reasons)
        self.assertEqual(active_counts(self.connection, "worua19", self.date), (5, 10))

    def test_new_kst_day_has_fresh_quota(self) -> None:
        kst = ZoneInfo("Asia/Seoul")
        old_date = usage_date(datetime(2026, 12, 31, 23, 59, tzinfo=kst))
        new_date = usage_date(datetime(2027, 1, 1, 0, 0, tzinfo=kst))
        self.assertEqual(old_date, "2026-12-31")
        self.assertEqual(new_date, "2027-01-01")

        for index in range(5):
            result = self._work_result(f"<biz-{index}@example.com>")
            decision = decide_draft_candidate(self.connection, self.account, result, old_date)
            self.assertTrue(decision.allowed, decision.reasons)

        result = self._work_result("<biz-new-day@example.com>")
        decision = decide_draft_candidate(self.connection, self.account, result, new_date)
        self.assertTrue(decision.allowed, decision.reasons)
        self.assertEqual(active_counts(self.connection, "biz", old_date), (5, 5))
        self.assertEqual(active_counts(self.connection, "biz", new_date), (1, 1))

    def test_cancelled_reservation_cannot_be_reused(self) -> None:
        result = self._work_result("<biz-cancel@example.com>")
        first = decide_draft_candidate(self.connection, self.account, result, self.date)
        self.assertTrue(first.allowed, first.reasons)
        self.assertTrue(
            cancel_draft(self.connection, "biz", "<biz-cancel@example.com>", self.date)
        )
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

        again = decide_draft_candidate(self.connection, self.account, result, self.date)
        self.assertFalse(again.allowed)
        self.assertIn("취소된 예약은 다시 예약할 수 없어요", again.reasons)

    def test_quote_does_not_reserve(self) -> None:
        message = make_message(
            "리뉴얼 견적 요청",
            "홈페이지 리뉴얼 견적 요청입니다. 비용과 일정을 알려주세요.",
        )
        result = classify(message, self.account)
        self.assertFalse(result.draft_eligible)

        decision = decide_draft_candidate(self.connection, self.account, result, self.date)
        self.assertFalse(decision.allowed)
        self.assertIn("견적·가격은 고위험", decision.reasons)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_unlisted_sender_does_not_reserve(self) -> None:
        account = make_account(allowed=("other@example.com",))
        message = make_message(
            "홈페이지 제작 요청",
            "홈페이지 제작을 진행해 주세요. 화면 구성을 알려주세요.",
        )
        result = classify(message, account)
        self.assertFalse(result.draft_eligible)

        decision = decide_draft_candidate(self.connection, account, result, self.date)
        self.assertFalse(decision.allowed)
        self.assertIn("허용 수신자 목록에 없음", decision.reasons)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_attachment_need_does_not_reserve(self) -> None:
        message = make_message(
            "첨부 서류 확인",
            "첨부한 서류를 확인해 주세요.",
            attachments=(AttachmentInfo("서류.pdf", ".pdf"),),
        )
        result = classify(message, self.account)
        self.assertEqual(result.subtype, "첨부 확인 필요")
        self.assertFalse(result.draft_eligible)

        decision = decide_draft_candidate(self.connection, self.account, result, self.date)
        self.assertFalse(decision.allowed)
        self.assertIn("첨부 내용 확인 필요", decision.reasons)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (0, 0))

    def test_reserve_candidate_is_idempotent_without_duplicate_row(self) -> None:
        result = self._work_result("<biz-direct@example.com>")
        reservation = reserve_candidate(
            self.connection,
            "biz",
            "<biz-direct@example.com>",
            self.date,
        )
        self.assertTrue(reservation.allowed)
        second = reserve_candidate(
            self.connection,
            "biz",
            "<biz-direct@example.com>",
            self.date,
        )
        self.assertTrue(second.allowed)
        self.assertTrue(second.idempotent)
        self.assertEqual(second.reservation["id"], reservation.reservation["id"])
        self.assertEqual(active_counts(self.connection, "biz", self.date), (1, 1))

    def test_concurrent_reservation_only_one_wins(self) -> None:
        for index in range(4):
            result = self._work_result(f"<biz-lock-{index}@example.com>")
            decision = decide_draft_candidate(self.connection, self.account, result, self.date)
            self.assertTrue(decision.allowed, decision.reasons)

        barrier = threading.Barrier(2)
        results: dict[str, object] = {}
        db_path = Path(self.tempdir.name) / "candidate.db"

        def worker(name: str) -> None:
            connection = connect(db_path)
            try:
                barrier.wait()
                results[name] = reserve_candidate(
                    connection,
                    "biz",
                    f"<biz-{name}@example.com>",
                    self.date,
                )
            finally:
                connection.close()

        threads = [
            threading.Thread(target=worker, args=("a",)),
            threading.Thread(target=worker, args=("b",)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        allowed = [result for result in results.values() if result.allowed]
        self.assertEqual(len(allowed), 1)
        self.assertEqual(active_counts(self.connection, "biz", self.date), (5, 5))


if __name__ == "__main__":
    unittest.main()