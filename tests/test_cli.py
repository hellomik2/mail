from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from mailbot.cli import main
from mailbot.storage import connect

from helpers import make_message, write_config


class CliTests(unittest.TestCase):
    def test_classify_file_json_for_work_request(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(
                [
                    "classify-file",
                    "sample/smoke/work-request.eml",
                    "--config",
                    "sample/smoke_settings.json",
                    "--format",
                    "json",
                ]
            )
        self.assertEqual(code, 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result["category"], "작업 필요")
        self.assertTrue(result["draft_eligible"])
        self.assertEqual(result["action"], "작업")


class _FakeGateway:
    account_id = "biz"

    def __init__(self, messages):
        self.messages = list(messages)

    def fetch_new(self, limit, since=None):
        return list(self.messages)[:limit]


class CliDraftCandidateTests(unittest.TestCase):
    def test_run_once_draft_candidates_does_not_reserve(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            config = write_config(
                root / "settings.json",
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
            messages = [
                make_message(
                    "홈페이지 리뉴얼 제작 요청",
                    "홈페이지 리뉴얼 제작을 시작합니다. 화면과 메뉴 범위를 알려주세요.",
                    message_id="<cli-candidate@example.com>",
                )
            ]
            gateways = {"biz": _FakeGateway(messages), "worua19": _FakeGateway([])}
            output = io.StringIO()
            with patch(
                "mailbot.collector.build_gateway",
                side_effect=lambda account, secrets: gateways[account.id],
            ), redirect_stdout(output):
                code = main(["run-once", "--config", str(config), "--draft-candidates"])

            self.assertEqual(code, 0)
            text = output.getvalue()
            self.assertIn("초안 후보(예약·생성 없음)", text)
            self.assertIn("[허용]", text)
            self.assertIn("예약은 하지 않아요", text)

            connection = connect(root / "settings.db")
            try:
                self.assertEqual(
                    connection.execute(
                        "SELECT COUNT(*) FROM draft_reservations"
                    ).fetchone()[0],
                    0,
                )
            finally:
                connection.close()


if __name__ == "__main__":
    unittest.main()
