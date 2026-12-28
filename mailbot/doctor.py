from __future__ import annotations

from .config import Settings
from .google_oauth import has_refresh_credentials
from .secrets import (
    CredentialError,
    KeyringBackendError,
    KeyringNotInstalled,
    MissingCredential,
    SecretStore,
)


EXPECTED_KEYS = {
    "gmail": "gmail_access_token",
    "naver": "naver_app_password",
}


def run_doctor(settings: Settings, secrets: SecretStore) -> list[tuple[str, str, str]]:
    results: list[tuple[str, str, str]] = []
    for account in settings.accounts:
        key = EXPECTED_KEYS.get(account.provider)
        if key is None:
            results.append((account.id, "UNSUPPORTED", account.provider))
            continue
        try:
            secrets.get(account.id, key)
            detail = key
            if account.provider == "gmail":
                refresh_state = "OK" if has_refresh_credentials(account.id, secrets) else "MISSING"
                detail = f"{key}, refresh={refresh_state}"
            results.append((account.id, "OK", detail))
        except MissingCredential:
            if account.provider == "gmail" and has_refresh_credentials(account.id, secrets):
                results.append((account.id, "OK", "gmail_refresh_token"))
            else:
                results.append((account.id, "MISSING", key))
        except KeyringNotInstalled as exc:
            results.append((account.id, "KEYRING_UNINSTALLED", str(exc)))
        except KeyringBackendError as exc:
            results.append((account.id, "KEYRING_ERROR", str(exc)))
        except CredentialError:
            results.append((account.id, "MISSING", key))

    telegram_keys = ("bot_token", "chat_id")
    try:
        bot_token = secrets.get("telegram", "bot_token")
        chat_id = secrets.get("telegram", "chat_id")
        if bot_token and chat_id:
            results.append(("telegram", "OK", "bot_token + chat_id 설정됨"))
        else:
            results.append(("telegram", "MISSING", "bot_token 또는 chat_id 누락"))
    except KeyringNotInstalled as exc:
        results.append(("telegram", "KEYRING_UNINSTALLED", str(exc)))
    except KeyringBackendError as exc:
        results.append(("telegram", "KEYRING_ERROR", str(exc)))
    except MissingCredential:
        results.append(("telegram", "미설정-선택", "auth-telegram 명령으로 등록 가능"))
    except CredentialError:
        results.append(("telegram", "MISSING", "bot_token 또는 chat_id 누락"))

    return results
