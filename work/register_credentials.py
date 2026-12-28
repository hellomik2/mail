from __future__ import annotations

import getpass
import sys

import keyring

ACCOUNTS = (
    ("biz", "gmail_access_token"),
    ("ollegim", "gmail_access_token"),
    ("worua19", "naver_app_password"),
)


def main() -> int:
    for account, key in ACCOUNTS:
        service = f"mailbot:{account}"
        try:
            existing = keyring.get_password(service, key)
        except Exception:
            existing = None
        suffix = " (기존 값 있음, 빈 줄로 유지)" if existing else ""
        value = getpass.getpass(f"{service} / {key}{suffix}: ")
        if not value:
            print(f"{service} / {key}: 건너뜀")
            continue
        try:
            keyring.set_password(service, key, value)
        except Exception as exc:
            print(f"{service} / {key}: 저장 실패 ({type(exc).__name__})")
            continue
        print(f"{service} / {key}: 등록됨")
    print("확인: python -B -m mailbot doctor --config config/settings.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())