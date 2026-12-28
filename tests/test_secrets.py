from __future__ import annotations

import os
import sys
import types
import unittest
from unittest.mock import patch

from mailbot.config import load_settings
from mailbot.doctor import run_doctor
from mailbot.secrets import (
    CredentialError,
    KeyringBackendError,
    KeyringNotInstalled,
    MissingCredential,
    SecretStore,
)


class _FakeKeyring(types.ModuleType):
    def __init__(self, values: dict[tuple[str, str], str]):
        super().__init__("keyring")
        self.values = values

    def get_password(self, service: str, name: str) -> str | None:
        return self.values.get((service, name))


class _FakeStore:
    def __init__(self, values: dict[str, str]):
        self.values = values

    def get(self, account_id: str, name: str) -> str:
        if account_id not in self.values:
            raise MissingCredential(f"missing credential '{name}' for account '{account_id}'")
        return self.values[account_id]


class SecretStoreTests(unittest.TestCase):
    def _install_keyring(self, values: dict[tuple[str, str], str]):
        module = _FakeKeyring(values)
        return patch.dict(sys.modules, {"keyring": module})

    def test_keyring_value_is_used(self) -> None:
        with self._install_keyring({("mailbot:biz", "gmail_access_token"): "token"}):
            self.assertEqual(SecretStore().get("biz", "gmail_access_token"), "token")

    def test_missing_credential_raises(self) -> None:
        with self._install_keyring({}):
            with self.assertRaises(CredentialError) as ctx:
                SecretStore().get("biz", "gmail_access_token")
        self.assertIn("gmail_access_token", str(ctx.exception))
        self.assertIn("biz", str(ctx.exception))

    def test_missing_credential_is_not_reported_as_keyring_error(self) -> None:
        with self._install_keyring({}):
            with self.assertRaises(MissingCredential):
                SecretStore().get("biz", "gmail_access_token")

    def test_keyring_not_installed_is_distinguished(self) -> None:
        with patch.dict(sys.modules, {"keyring": None}):
            with self.assertRaises(KeyringNotInstalled):
                SecretStore().get("biz", "gmail_access_token")

    def test_keyring_backend_error_is_distinguished(self) -> None:
        module = _FakeKeyring({})

        def boom(service: str, name: str) -> str:
            raise RuntimeError("backend unavailable")

        module.get_password = boom
        with patch.dict(sys.modules, {"keyring": module}):
            with self.assertRaises(KeyringBackendError):
                SecretStore().get("biz", "gmail_access_token")

    def test_env_override_only_when_allowed(self) -> None:
        environment = {"MAILBOT_BIZ_GMAIL_ACCESS_TOKEN": "env-token"}
        with self._install_keyring({}), patch.dict(os.environ, environment):
            with self.assertRaises(CredentialError):
                SecretStore().get("biz", "gmail_access_token")
            self.assertEqual(
                SecretStore(allow_env=True).get("biz", "gmail_access_token"),
                "env-token",
            )

    def test_doctor_reports_each_account(self) -> None:
        settings = load_settings("sample/smoke_settings.json")
        full = _FakeStore(
            {
                "biz": "token",
                "worua19": "app-password",
                "ollegim": "token",
            }
        )
        self.assertEqual(
            [status for _account, status, _key in run_doctor(settings, full)],
            ["OK", "OK", "OK", "미설정-선택"],
        )

        partial = _FakeStore({"biz": "token", "worua19": "app-password"})
        self.assertEqual(
            [status for _account, status, _key in run_doctor(settings, partial)],
            ["OK", "OK", "MISSING", "미설정-선택"],
        )

    def test_doctor_reports_keyring_states_without_leaking_secrets(self) -> None:
        settings = load_settings("sample/smoke_settings.json")
        environment = {"MAILBOT_BIZ_GMAIL_ACCESS_TOKEN": "env-token-value"}
        with patch.dict(sys.modules, {"keyring": None}), patch.dict(os.environ, environment):
            results = run_doctor(settings, SecretStore())
        self.assertTrue(all(status == "KEYRING_UNINSTALLED" for _account, status, _detail in results))
        details = " ".join(detail for _account, _status, detail in results)
        self.assertNotIn("env-token-value", details)

    def test_doctor_reports_keyring_backend_errors(self) -> None:
        settings = load_settings("sample/smoke_settings.json")
        module = _FakeKeyring({})

        def boom(service: str, name: str) -> str:
            raise RuntimeError("backend unavailable")

        module.get_password = boom
        with patch.dict(sys.modules, {"keyring": module}):
            results = run_doctor(settings, SecretStore())
        self.assertTrue(all(status == "KEYRING_ERROR" for _account, status, _detail in results))
        self.assertNotIn("backend unavailable", " ".join(detail for _account, _status, detail in results))


if __name__ == "__main__":
    unittest.main()