from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    pass


SECRET_KEY_NAMES = {
    "password",
    "passwd",
    "secret",
    "client_secret",
    "access_token",
    "refresh_token",
    "api_key",
    "private_key",
    "authorization",
    "bot_token",
    "telegram_token",
    "token",
}


@dataclass(frozen=True)
class AccountSettings:
    id: str
    address: str
    provider: str
    allowed_senders: tuple[str, ...]
    low_risk_types: tuple[str, ...]
    draft_subtypes: tuple[str, ...]


@dataclass(frozen=True)
class Settings:
    app: dict
    accounts: tuple[AccountSettings, ...]
    limits: dict
    retention: dict
    llm: dict
    paths: dict
    raw: dict

    def account(self, account_id: str) -> AccountSettings:
        for account in self.accounts:
            if account.id == account_id:
                return account
        raise KeyError(account_id)

    def account_for_address(self, address: str) -> AccountSettings | None:
        normalized = address.strip().lower()
        for account in self.accounts:
            if account.address.lower() == normalized:
                return account
        return None


def _contains_secret_key(value: Any, path: str = "$") -> str | None:
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in SECRET_KEY_NAMES:
                return f"{path}.{key}"
            found = _contains_secret_key(child, f"{path}.{key}")
            if found:
                return found
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found = _contains_secret_key(child, f"{path}[{index}]")
            if found:
                return found
    return None


def _require_positive_number(value: Any, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ConfigError(f"{name} must be a positive number")


def load_settings(path: str | Path) -> Settings:
    settings_path = Path(path)
    try:
        raw = json.loads(settings_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"settings file not found: {settings_path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"settings file is not valid JSON: {exc}") from exc

    secret_path = _contains_secret_key(raw)
    if secret_path:
        raise ConfigError(f"secret-like key found in settings: {secret_path}; keep credentials in the OS keyring")

    app = raw.get("app")
    accounts_raw = raw.get("accounts")
    limits = raw.get("limits")
    retention = raw.get("retention")
    llm = raw.get("llm", {})
    paths = raw.get("paths")

    if not isinstance(app, dict):
        raise ConfigError("app must be an object")
    if not isinstance(accounts_raw, list) or not accounts_raw:
        raise ConfigError("accounts must be a non-empty array")
    if not isinstance(limits, dict):
        raise ConfigError("limits must be an object")
    if not isinstance(retention, dict):
        raise ConfigError("retention must be an object")
    if not isinstance(paths, dict):
        raise ConfigError("paths must be an object")

    _require_positive_number(app.get("poll_interval_seconds"), "app.poll_interval_seconds")
    _require_positive_number(limits.get("drafts_per_account_per_day"), "limits.drafts_per_account_per_day")
    _require_positive_number(limits.get("drafts_total_per_day"), "limits.drafts_total_per_day")
    _require_positive_number(retention.get("body_days"), "retention.body_days")
    _require_positive_number(retention.get("audit_days"), "retention.audit_days")

    accounts: list[AccountSettings] = []
    seen_ids: set[str] = set()
    seen_addresses: set[str] = set()
    for index, item in enumerate(accounts_raw):
        if not isinstance(item, dict):
            raise ConfigError(f"accounts[{index}] must be an object")
        required = ("id", "address", "provider", "allowed_senders", "low_risk_types", "draft_subtypes")
        missing = [key for key in required if key not in item]
        if missing:
            raise ConfigError(f"accounts[{index}] missing keys: {', '.join(missing)}")
        account_id = str(item["id"]).strip()
        address = str(item["address"]).strip()
        provider = str(item["provider"]).strip().lower()
        if not account_id or "@" not in address:
            raise ConfigError(f"accounts[{index}] has an invalid id or address")
        if provider not in {"gmail", "naver"}:
            raise ConfigError(f"accounts[{index}] provider must be gmail or naver")
        if account_id in seen_ids:
            raise ConfigError(f"duplicate account id: {account_id}")
        if address.lower() in seen_addresses:
            raise ConfigError(f"duplicate account address: {address}")
        seen_ids.add(account_id)
        seen_addresses.add(address.lower())

        allowed = item["allowed_senders"]
        low_risk = item["low_risk_types"]
        draft_subtypes = item["draft_subtypes"]
        if not isinstance(allowed, list) or not all(isinstance(x, str) for x in allowed):
            raise ConfigError(f"accounts[{index}].allowed_senders must be an array of strings")
        if not isinstance(low_risk, list) or not all(isinstance(x, str) for x in low_risk):
            raise ConfigError(f"accounts[{index}].low_risk_types must be an array of strings")
        if not isinstance(draft_subtypes, list) or not all(isinstance(x, str) for x in draft_subtypes):
            raise ConfigError(f"accounts[{index}].draft_subtypes must be an array of strings")

        accounts.append(
            AccountSettings(
                id=account_id,
                address=address,
                provider=provider,
                allowed_senders=tuple(sender.strip().lower() for sender in allowed),
                low_risk_types=tuple(low_risk),
                draft_subtypes=tuple(draft_subtypes),
            )
        )

    return Settings(
        app=app,
        accounts=tuple(accounts),
        limits=limits,
        retention=retention,
        llm=llm if isinstance(llm, dict) else {},
        paths=paths,
        raw=raw,
    )


def extract_email(value: str) -> str:
    match = re.search(r"<([^>]+)>", value)
    candidate = match.group(1) if match else value
    return candidate.strip().strip('"').lower()
