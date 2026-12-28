#!/usr/bin/env python3
"""auth-gmail 흐름을 실행하고 인증 URL을 파일에 저장한 뒤 콜백을 기다려요."""
import sys, os, json, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mailbot.cli import _cmd_auth_gmail
import argparse

# /tmp 대신 작업 폴더 사용
url_file = os.path.join(os.path.dirname(__file__), "auth_url.txt")
os.makedirs(os.path.dirname(url_file), exist_ok=True)

class UrlSink:
    def __init__(self, path):
        self.path = path
    def __call__(self, url):
        with open(self.path, "w") as f:
            f.write(url)
        print(f"인증 URL이 {self.path}에 저장됐어요.", flush=True)

args = argparse.Namespace(
    account="biz",
    client_json=None,
    no_browser=True,
    send=True,
    timeout=300,
    config="config/settings.json",
    db=None,
)

# URL 저장소를 주입하기 위해 내부 함수를 직접 호출
from mailbot.google_oauth import run_local_oauth_flow, GMAIL_READONLY_SCOPE, GMAIL_SEND_SCOPE
from mailbot.secrets import SecretStore
from mailbot.config import load_settings

settings = load_settings(args.config)
account = settings.account(args.account)
secret_store = SecretStore()
scope = f"{GMAIL_READONLY_SCOPE} {GMAIL_SEND_SCOPE}"

url_sink = UrlSink(url_file)
try:
    meta = run_local_oauth_flow(
        account_id=account.id,
        account_address=account.address,
        secret_store=secret_store,
        open_browser=False,
        timeout_seconds=args.timeout,
        url_sink=url_sink,
        scope=scope,
    )
    print(f"성공: {meta}", flush=True)
except Exception as e:
    print(f"실패: {e}", flush=True)
    sys.exit(1)
