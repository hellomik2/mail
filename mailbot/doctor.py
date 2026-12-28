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
    return results
