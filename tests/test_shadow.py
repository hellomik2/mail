from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from mailbot.cli import main
from mailbot.collector import run_once
from mailbot.config import load_settings
from mailbot.secrets import SecretStore
from mailbot.shadow import build_shadow_report, format_shadow_report
from mailbot.storage import connect

from helpers import make_message, write_config


class _FakeGateway:
    def __init__(self, messages):
        self.messages = list(messages)

    def fetch_new(self, limit, since=None):
        return list(self.messages)[:limit]


class ShadowModeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config_path = write_config(
            self.root / "settings.json",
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
                    "allowed_senders": ["wfyjk0307@naver.com"],
                    "low_risk_types": ["정보 공유(확인만)", "일정 확인"],
                    "draft_subtypes": ["답변 필요(초안 대상)"],
                },
            ],
        )
        self.settings = load_settings(self.config_path)
        self.db_path = self.root / "settings.db"

    def test_shadow_run_records_metrics_without_creating_draft_reservations(self) -> None:
        messages = [
            make_message(
                "홈페이지 리뉴얼 제작 요청",
                "홈페이지 리뉴얼 제작 진행 부탁드립니다. 화면과 메뉴 구성을 알려주세요.",
                account="worua19",
                sender="wfyjk0307@naver.com",
                recipients=("worua19@naver.com",),
                message_id="<shadow-1@example.com>",
            )
        ]
        gateways = {"biz": _FakeGateway([]), "worua19": _FakeGateway(messages)}
        conn = connect(self.db_path)
        try:
            with patch(
                "mailbot.collector.build_gateway",
                side_effect=lambda acc, _sec: gateways[acc.id],
            ):
                out1 = run_once(self.settings, conn, SecretStore(), mode="shadow")
                out2 = run_once(self.settings, conn, SecretStore(), mode="shadow")

            self.assertEqual(out1.mode, "shadow")
            self.assertGreaterEqual(out1.duration_ms, 0)
            self.assertEqual(len(out1.processed), 1)
            self.assertEqual(out2.duplicates, 1)

            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            self.assertIn("run_metrics", tables)
            self.assertNotIn("draft_reservations", tables)

            report = build_shadow_report(conn, days=7)
            self.assertEqual(report["runs_total"], 2)
            self.assertEqual(report["runs_by_mode"], {"shadow": 2})
            self.assertEqual(report["processed_in_runs"], 1)
            self.assertEqual(report["duplicates_in_runs"], 1)
            self.assertEqual(report["failures_in_runs"], 0)
            self.assertTrue(report["within_auto_target"])
            self.assertEqual(report["draft_candidates"], 1)

            rendered = format_shadow_report(report)
            self.assertIn("그림자 모드·실측 보고", rendered)
            self.assertNotIn("wfyjk0307@naver.com", rendered)
            self.assertNotIn("홈페이지 리뉴얼", rendered)
        finally:
            conn.close()

    def test_cli_log_time_and_shadow_report_json(self) -> None:
        buf1 = io.StringIO()
        with redirect_stdout(buf1):
            code1 = main(
                [
                    "log-time",
                    "--config",
                    str(self.config_path),
                    "--db",
                    str(self.db_path),
                    "--minutes",
                    "35",
                    "--phase",
                    "baseline",
                    "--date",
                    "2026-12-28",
                    "--note",
                    "오전 확인",
                ]
            )
        self.assertEqual(code1, 0)
        self.assertIn("35.0분", buf1.getvalue())

        buf2 = io.StringIO()
        with redirect_stdout(buf2):
            code2 = main(
                [
                    "shadow-report",
                    "--config",
                    str(self.config_path),
                    "--db",
                    str(self.db_path),
                    "--days",
                    "7",
                    "--format",
                    "json",
                ]
            )
        self.assertEqual(code2, 0)
        payload = json.loads(buf2.getvalue())
        self.assertEqual(payload["human_time"]["baseline"]["days_logged"], 1)
        self.assertEqual(payload["human_time"]["baseline"]["avg_minutes_per_day"], 35.0)


if __name__ == "__main__":
    unittest.main()
