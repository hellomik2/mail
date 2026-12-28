from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mailbot.config import ConfigError, load_settings

from helpers import write_config


class ConfigTests(unittest.TestCase):
    def test_load_default_settings(self) -> None:
        settings = load_settings(Path(__file__).resolve().parents[1] / "config" / "settings.json")
        self.assertEqual(len(settings.accounts), 3)
        self.assertEqual(settings.app["poll_interval_seconds"], 600)
        self.assertEqual(settings.limits["drafts_per_account_per_day"], 5)
        self.assertEqual(settings.limits["drafts_total_per_day"], 10)

    def test_secret_like_key_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            payload = {
                "app": {"poll_interval_seconds": 600},
                "accounts": [
                    {
                        "id": "biz",
                        "address": "biz@publikgasan.com",
                        "provider": "gmail",
                        "allowed_senders": [],
                        "low_risk_types": [],
                        "draft_subtypes": [],
                    }
                ],
                "limits": {"drafts_per_account_per_day": 5, "drafts_total_per_day": 10},
                "retention": {"body_days": 30, "audit_days": 180},
                "llm": {"api_key": "placeholder"},
                "paths": {"db": str(Path(tmp) / "test.db")},
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_settings(path)

    def test_duplicate_address_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            account = {
                "id": "biz",
                "address": "biz@publikgasan.com",
                "provider": "gmail",
                "allowed_senders": [],
                "low_risk_types": [],
                        "draft_subtypes": [],
            }
            payload = {
                "app": {"poll_interval_seconds": 600},
                "accounts": [account, dict(account, id="biz2")],
                "limits": {"drafts_per_account_per_day": 5, "drafts_total_per_day": 10},
                "retention": {"body_days": 30, "audit_days": 180},
                "paths": {"db": str(Path(tmp) / "test.db")},
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_settings(path)

    def test_non_positive_cap_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            payload = {
                "app": {"poll_interval_seconds": 600},
                "accounts": [
                    {
                        "id": "biz",
                        "address": "biz@publikgasan.com",
                        "provider": "gmail",
                        "allowed_senders": [],
                        "low_risk_types": [],
                        "draft_subtypes": [],
                    }
                ],
                "limits": {"drafts_per_account_per_day": 0, "drafts_total_per_day": 10},
                "retention": {"body_days": 30, "audit_days": 180},
                "paths": {"db": str(Path(tmp) / "test.db")},
            }
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_settings(path)


if __name__ == "__main__":
    unittest.main()
