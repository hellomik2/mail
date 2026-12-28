from __future__ import annotations

import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from mailbot.draft_quota import (
    QuotaLimits,
    active_counts,
    cancel_draft,
    ensure_schema,
    quota_decision,
    reserve_candidate,
    reserve_draft,
    usage_date,
)
from mailbot.storage import connect


class DraftQuotaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.connection = connect(Path(self.tempdir.name) / "quota.db")
        self.addCleanup(self.connection.close)
        ensure_schema(self.connection)

    def test_usage_date_uses_kst_midnight(self) -> None:
        kst = ZoneInfo("Asia/Seoul")
        self.assertEqual(usage_date(datetime(2026, 12, 31, 23, 59, tzinfo=kst)), "2026-12-31")
        self.assertEqual(usage_date(datetime(2027, 1, 1, 0, 0, tzinfo=kst)), "2027-01-01")

    def test_quota_decision_boundaries(self) -> None:
        allowed = quota_decision(4, 9)
        self.assertTrue(allowed.allowed)
        self.assertEqual(quota_decision(5, 9).allowed, False)
        self.assertIn("계정 상한 5 도달", quota_decision(5, 9).reasons)
        self.assertIn("전체 상한 10 도달", quota_decision(4, 10).reasons)
        self.assertEqual(quota_decision(0, 0, QuotaLimits(2, 3)).allowed, True)
        self.assertEqual(quota_decision(2, 2, QuotaLimits(2, 3)).allowed, False)

    def test_reserve_enforces_account_and_total_caps(self) -> None:
        date = "2026-12-31"
        for index in range(5):
            _row, allowed, reasons = reserve_draft(self.connection, "biz", f"<biz-{index}>", date)
            self.assertTrue(allowed, reasons)
        _row, allowed, reasons = reserve_draft(self.connection, "biz", "<biz-5>", date)
        self.assertFalse(allowed)
        self.assertIn("계정 상한 5 도달", reasons)

        for index in range(5):
            _row, allowed, reasons = reserve_draft(self.connection, "worua19", f"<worua19-{index}>", date)
            self.assertTrue(allowed, reasons)
        _row, allowed, reasons = reserve_draft(self.connection, "worua19", "<worua19-5>", date)
        self.assertFalse(allowed)
        self.assertIn("전체 상한 10 도달", reasons)

    def test_duplicate_reservation_does_not_increase_count(self) -> None:
        date = "2026-12-31"
        first, allowed, _ = reserve_draft(self.connection, "biz", "<same>", date)
        self.assertTrue(allowed)
        second, allowed, reasons = reserve_draft(self.connection, "biz", "<same>", date)
        self.assertFalse(allowed)
        self.assertIn("이미 예약됨", reasons)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(active_counts(self.connection, "biz", date), (1, 1))

    def test_cancel_frees_slot_and_approval_stays_active(self) -> None:
        date = "2026-12-31"
        for index in range(5):
            _row, allowed, _ = reserve_draft(self.connection, "biz", f"<biz-{index}>", date)
            self.assertTrue(allowed)
        self.assertTrue(cancel_draft(self.connection, "biz", "<biz-0>", date))
        self.assertEqual(active_counts(self.connection, "biz", date), (4, 4))
        _row, allowed, reasons = reserve_draft(self.connection, "biz", "<biz-5>", date)
        self.assertTrue(allowed, reasons)

        _row, allowed, _ = reserve_draft(self.connection, "worua19", "<worua19-0>", date)
        self.assertTrue(allowed)
        self.assertTrue(cancel_draft(self.connection, "biz", "<biz-1>", date))
        _row, allowed, reasons = reserve_draft(self.connection, "biz", "<biz-6>", date)
        self.assertTrue(allowed, reasons)

    def test_previous_day_active_reservation_is_reused_for_new_day(self) -> None:
        yesterday = "2026-12-31"
        today = "2027-01-01"
        first = reserve_candidate(self.connection, "biz", "<biz-reuse@example.com>", yesterday)
        self.assertTrue(first.allowed, first.reasons)

        second = reserve_candidate(self.connection, "biz", "<biz-reuse@example.com>", today)
        self.assertTrue(second.allowed, second.reasons)
        self.assertTrue(second.idempotent)
        self.assertEqual(second.reservation["id"], first.reservation["id"])
        self.assertEqual(second.reservation["usage_date"], today)
        self.assertEqual(active_counts(self.connection, "biz", yesterday), (0, 0))
        self.assertEqual(active_counts(self.connection, "biz", today), (1, 1))

    def test_usage_date_is_isolated(self) -> None:
        reserve_draft(self.connection, "biz", "<old>", "2026-12-31")
        _row, allowed, reasons = reserve_draft(self.connection, "biz", "<new>", "2027-01-01")
        self.assertTrue(allowed, reasons)
        self.assertEqual(active_counts(self.connection, "biz", "2026-12-31"), (1, 1))
        self.assertEqual(active_counts(self.connection, "biz", "2027-01-01"), (1, 1))


if __name__ == "__main__":
    unittest.main()
