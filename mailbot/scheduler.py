from __future__ import annotations

import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from .collector import run_once as run_collect
from .config import Settings
from .secrets import SecretStore
from .storage import connect, init_db

KST = ZoneInfo("Asia/Seoul")


def kst_now() -> datetime:
    return datetime.now(KST)


def daily_key(moment: datetime | None = None) -> str:
    current = (moment or kst_now()).astimezone(KST)
    return current.date().isoformat()


def run_once(
    settings: Settings,
    db_path: str,
    secrets: SecretStore,
    include_filtered: bool = False,
    mode: str = "normal",
):
    connection = connect(db_path)
    init_db(connection)
    try:
        return run_collect(
            settings,
            connection,
            secrets,
            include_filtered=include_filtered,
            mode=mode,
        )
    finally:
        connection.close()


def daemon(
    settings: Settings,
    db_path: str,
    secrets: SecretStore,
    include_filtered: bool = False,
    mode: str = "normal",
) -> None:
    interval = int(settings.app["poll_interval_seconds"])
    print(f"{interval}초 간격으로 새 메일을 확인해요({mode}). 실행 위치: {db_path}")
    print("자동 발송은 하지 않아요. Ctrl+C로 멈춰요.")
    while True:
        started = time.monotonic()
        try:
            outcome = run_once(
                settings,
                db_path,
                secrets,
                include_filtered=include_filtered,
                mode=mode,
            )
            print(
                f"[{kst_now():%Y-%m-%d %H:%M:%S}] 처리 {len(outcome.processed)}건, "
                f"중복 {outcome.duplicates}건, 실패 {len(outcome.failures)}건"
            )
            for account, status in outcome.account_status.items():
                print(f"  계정 {account}: {status}")
        except KeyboardInterrupt:
            raise
        except Exception as exc:
            print(f"[{kst_now():%Y-%m-%d %H:%M:%S}] 실행 보류: {type(exc).__name__}: {exc}")
        elapsed = time.monotonic() - started
        remaining = max(0, interval - elapsed)
        if remaining:
            time.sleep(remaining)
