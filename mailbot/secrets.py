from __future__ import annotations

import os
from typing import Optional


class CredentialError(RuntimeError):
    pass


class MissingCredential(CredentialError):
    """A simple credential is not registered in the keyring or environment."""


class KeyringUnavailable(CredentialError):
    """The OS keyring package or its backend cannot be used."""


class KeyringNotInstalled(KeyringUnavailable):
    """The keyring package itself is not installed (ImportError)."""


class KeyringBackendError(KeyringUnavailable):
    """The keyring backend raised while accessing credentials."""


class SecretStore:
    """Read secrets from the OS keyring, with an explicit env override for tests.

    Credentials are never read from the repository, config files, or logs. The
    env fallback is opt-in so a forgotten keyring cannot silently fail open.
    """

    def __init__(self, allow_env: bool = False) -> None:
        self.allow_env = allow_env

    def get(self, account_id: str, name: str) -> str:
        env_name = f"MAILBOT_{account_id.upper()}_{name.upper()}"

        def env_value() -> str | None:
            return os.environ.get(env_name)

        try:
            import keyring  # type: ignore
        except ImportError as exc:
            if self.allow_env:
                value = env_value()
                if value:
                    return value
            raise KeyringNotInstalled(
                "keyring 패키지가 설치되어 있지 않아요. 'pip install keyring'으로 설치한 뒤 다시 확인해요."
            ) from exc

        try:
            value = keyring.get_password(f"mailbot:{account_id}", name)
        except Exception as exc:
            if self.allow_env:
                value = env_value()
                if value:
                    return value
            raise KeyringBackendError(
                f"키링 백엔드에 접근하지 못했어요: {type(exc).__name__}"
            ) from exc

        if value:
            return value

        if self.allow_env:
            value = env_value()
            if value:
                return value

        raise MissingCredential(
            f"자격증명 '{name}'이(가) 계정 '{account_id}'에 등록되어 있지 않아요. "
            "OS 키링이나 비밀 관리 도구에 저장해 주세요."
        )

    def set(self, account_id: str, name: str, value: str) -> None:
        if not value:
            raise CredentialError(f"자격증명 '{name}' 값이 비어 있어요.")
        try:
            import keyring  # type: ignore
        except ImportError as exc:
            raise KeyringNotInstalled(
                "keyring 패키지가 설치되어 있지 않아요. 'pip install keyring'으로 설치한 뒤 다시 확인해요."
            ) from exc
        try:
            keyring.set_password(f"mailbot:{account_id}", name, value)
        except Exception as exc:
            raise KeyringBackendError(
                f"키링 백엔드에 저장하지 못했어요: {type(exc).__name__}"
            ) from exc
