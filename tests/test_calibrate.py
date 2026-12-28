from __future__ import annotations

import csv
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from mailbot.calibrate import run_calibration
from mailbot.cli import main


LABELS_FIELDS = [
    "id",
    "file",
    "sample_type",
    "account",
    "label_category",
    "label_subtype",
    "label_detail",
    "label_draft_eligible",
    "is_core",
    "status",
    "note",
]


def _write_labels(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LABELS_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def _row(
    index: int,
    file_name: str,
    *,
    account: str = "biz",
    category: str = "작업 필요",
    subtype: str = "답변 필요(초안 대상)",
    draft: str = "true",
    core: str = "false",
    note: str = "",
) -> dict:
    return {
        "id": str(index),
        "file": str((Path(__file__).resolve().parents[1] / "sample" / "smoke" / file_name).resolve()),
        "sample_type": "virtual_anonymous",
        "account": account,
        "label_category": category,
        "label_subtype": subtype,
        "label_detail": "",
        "label_draft_eligible": draft,
        "is_core": core,
        "status": "ready",
        "note": note,
    }


class CalibrateGateTests(unittest.TestCase):
    def test_incomplete_labels_fail_gate(self) -> None:
        files = ["work-request.eml", "quote-request.eml", "info-share.eml", "personal.eml", "ad.eml"]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "labels.csv"
            rows = [
                _row(index, files[(index - 1) % len(files)], draft="true" if index % 2 else "false")
                for index in range(1, 11)
            ]
            _write_labels(path, rows)

            report = run_calibration(path, "sample/smoke_settings.json")
            self.assertEqual(report.total_rows, 10)
            self.assertEqual(report.ready_rows, 10)
            self.assertFalse(report.complete)

            output = io.StringIO()
            with redirect_stdout(output):
                code = main(
                    [
                        "calibrate",
                        "--labels",
                        str(path),
                        "--config",
                        "sample/smoke_settings.json",
                    ]
                )
            self.assertEqual(code, 2)
            self.assertIn("미달 10/20", output.getvalue())

    def test_sample_twenty_rows_are_fully_aligned(self) -> None:
        report = run_calibration("sample/labels.csv", "sample/smoke_settings.json")
        self.assertEqual(report.total_rows, 20)
        self.assertEqual(report.ready_rows, 20)
        self.assertEqual(report.category_matches, 20)
        self.assertEqual(report.subtype_matches, 15)
        self.assertEqual(report.draft_matches, 20)
        self.assertEqual(report.mismatch_count, 0)
        self.assertEqual(report.allowlist_blocked_drafts, 0)
        self.assertTrue(report.complete)

    def test_empty_allowed_senders_is_reported_as_safety_block(self) -> None:
        report = run_calibration("sample/labels.csv", "config/settings.json")
        self.assertGreaterEqual(report.allowlist_blocked_drafts, 1)
        self.assertFalse(any(issue["issue"] == "초안 가능 불일치" for issue in report.mismatches))
        self.assertTrue(
            any(issue["issue"] == "설정 안전 보류(허용 발신자)" for issue in report.mismatches)
        )

    def test_counts_ad_spam_and_draft_errors(self) -> None:
        root = Path(__file__).resolve().parents[1]
        work_file = str((root / "sample" / "smoke" / "work-request.eml").resolve())
        ad_file = str((root / "sample" / "smoke" / "ad.eml").resolve())
        quote_file = str((root / "sample" / "smoke" / "quote-request.eml").resolve())
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "labels.csv"
            fields = [
                "id",
                "file",
                "sample_type",
                "account",
                "label_category",
                "label_subtype",
                "label_detail",
                "label_draft_eligible",
                "is_core",
                "status",
                "note",
            ]
            rows = []
            for index in range(1, 21):
                if index == 1:
                    rows.append(
                        {
                            "id": "1",
                            "file": ad_file,
                            "sample_type": "virtual_anonymous",
                            "account": "biz",
                            "label_category": "광고성·스팸",
                            "label_subtype": "",
                            "label_detail": "광고성",
                            "label_draft_eligible": "false",
                            "is_core": "false",
                            "status": "ready",
                            "note": "광고성",
                        }
                    )
                elif index == 2:
                    rows.append(
                        {
                            "id": "2",
                            "file": ad_file,
                            "sample_type": "virtual_anonymous",
                            "account": "biz",
                            "label_category": "광고성·스팸",
                            "label_subtype": "",
                            "label_detail": "스팸",
                            "label_draft_eligible": "false",
                            "is_core": "false",
                            "status": "ready",
                            "note": "스팸",
                        }
                    )
                elif index == 3:
                    rows.append(
                        {
                            "id": "3",
                            "file": work_file,
                            "sample_type": "virtual_anonymous",
                            "account": "biz",
                            "label_category": "작업 필요",
                            "label_subtype": "답변 필요(초안 대상)",
                            "label_detail": "",
                            "label_draft_eligible": "false",
                            "is_core": "false",
                            "status": "ready",
                            "note": "불필요 초안",
                        }
                    )
                elif index == 4:
                    rows.append(
                        {
                            "id": "4",
                            "file": quote_file,
                            "sample_type": "virtual_anonymous",
                            "account": "biz",
                            "label_category": "작업 필요",
                            "label_subtype": "답변 필요(초안 대상)",
                            "label_detail": "",
                            "label_draft_eligible": "true",
                            "is_core": "false",
                            "status": "ready",
                            "note": "누락 초안",
                        }
                    )
                else:
                    rows.append(
                        {
                            "id": str(index),
                            "file": work_file,
                            "sample_type": "virtual_anonymous",
                            "account": "biz",
                            "label_category": "작업 필요",
                            "label_subtype": "답변 필요(초안 대상)",
                            "label_detail": "",
                            "label_draft_eligible": "true",
                            "is_core": "false",
                            "status": "ready",
                            "note": "",
                        }
                    )
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)

            report = run_calibration(path, "sample/smoke_settings.json")
            self.assertEqual(report.total_rows, 20)
            self.assertEqual(report.ready_rows, 20)
            self.assertFalse(report.complete)
            self.assertGreater(report.mismatch_count, 0)
            self.assertFalse(report.composition_valid)
            self.assertEqual(report.ad_total, 1)
            self.assertEqual(report.spam_total, 1)
            self.assertEqual(report.ad_spam_detected, 2)
            self.assertEqual(report.unnecessary_drafts, 1)
            self.assertEqual(report.missed_drafts, 1)


if __name__ == "__main__":
    unittest.main()
