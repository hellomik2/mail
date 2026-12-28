from __future__ import annotations

import csv
import json
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .config import ConfigError, Settings, load_settings


@dataclass(frozen=True)
class AddressBookEntry:
    account: str
    sender: str
    note: str = ""
    approved: bool = False


def read_address_book(path: str | Path) -> list[AddressBookEntry]:
    book_path = Path(path)
    try:
        handle = book_path.open(encoding="utf-8-sig", newline="")
    except FileNotFoundError as exc:
        raise ConfigError(f"address book not found: {book_path}") from exc

    entries: list[AddressBookEntry] = []
    with handle:
        reader = csv.DictReader(handle)
        required = {"account", "sender", "note", "approved"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ConfigError("address book needs columns: account,sender,note,approved")
        for line_number, row in enumerate(reader, start=2):
            account = (row.get("account") or "").strip()
            sender = (row.get("sender") or "").strip().lower()
            note = (row.get("note") or "").strip()
            approved_raw = (row.get("approved") or "false").strip().lower()
            if approved_raw not in {"true", "false", "1", "0", "y", "n", "yes", "no"}:
                raise ConfigError(f"address book line {line_number}: approved must be true/false")
            if not account and not sender:
                continue
            if not sender:
                continue
            if "@" not in sender:
                raise ConfigError(f"address book line {line_number}: invalid sender")
            entries.append(
                AddressBookEntry(
                    account=account,
                    sender=sender,
                    note=note,
                    approved=approved_raw in {"true", "1", "y", "yes"},
                )
            )
    return entries


def _settings_raw(path: str | Path) -> dict:
    settings_path = Path(path)
    try:
        return json.loads(settings_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"settings file not found: {settings_path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"settings file is not valid JSON: {exc}") from exc


def _write_settings_atomic(path: Path, raw: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.with_suffix(path.suffix + ".bak")
    if path.exists():
        shutil.copy2(path, backup)
    fd, temporary = tempfile.mkstemp(prefix=".settings-", suffix=".json", dir=path.parent)
    try:
        with open(fd, "w", encoding="utf-8") as handle:
            json.dump(raw, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        Path(temporary).replace(path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def sync(settings_path: str | Path, entries: Iterable[AddressBookEntry], dry_run: bool = False) -> dict:
    raw = _settings_raw(settings_path)
    accounts = raw.get("accounts")
    if not isinstance(accounts, list):
        raise ConfigError("settings.accounts must be an array")

    account_ids = {str(account.get("id", "")) for account in accounts}
    unknown = sorted({entry.account for entry in entries if entry.account not in account_ids})
    if unknown:
        raise ConfigError(f"address book has unknown account ids: {', '.join(unknown)}")

    allowed: dict[str, list[str]] = {account_id: [] for account_id in account_ids}
    for entry in entries:
        if not entry.approved:
            continue
        current = allowed.setdefault(entry.account, [])
        if entry.sender not in current:
            current.append(entry.sender)

    for account in accounts:
        account["allowed_senders"] = sorted(allowed.get(str(account["id"]), []))

    if dry_run:
        return {"accounts": allowed, "written": False}

    _write_settings_atomic(Path(settings_path), raw)
    return {"accounts": allowed, "written": True, "backup": str(Path(settings_path).with_suffix(Path(settings_path).suffix + ".bak"))}


def compare(settings: Settings, entries: Iterable[AddressBookEntry]) -> dict[str, list[str]]:
    approved: dict[str, set[str]] = {account.id: set() for account in settings.accounts}
    for entry in entries:
        if entry.approved:
            approved.setdefault(entry.account, set()).add(entry.sender)

    missing: list[str] = []
    extra: list[str] = []
    for account in settings.accounts:
        configured = set(account.allowed_senders)
        book = approved.get(account.id, set())
        for sender in sorted(book - configured):
            missing.append(f"{account.id}: {sender}")
        for sender in sorted(configured - book):
            extra.append(f"{account.id}: {sender}")
    return {"missing_in_settings": missing, "extra_in_settings": extra}
