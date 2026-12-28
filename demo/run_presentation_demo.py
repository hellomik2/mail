#!/usr/bin/env python3
"""발표용 3개 메일 분류/초안 시연 스크립트.

실제 메일을 발송하지 않고, demo/emails 의 .eml 파일을 로컬에서 처리해요.
발표 중에는 10분 주기 수집 작업을 비활성화하고, 데모는 수동 결과만 보여 줘요.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = ROOT / "demo"
CONFIG_PATH = DEMO_DIR / "demo-settings.json"
EMAILS = {
    "worua19": DEMO_DIR / "emails" / "worua19_pinhub.eml",
    "biz": DEMO_DIR / "emails" / "biz_outage.eml",
    "ollegim": DEMO_DIR / "emails" / "ollegim_vercel_failure.eml",
}
LABELS = {
    "worua19": "핀허브 물권 자료 전달",
    "biz": "퍼블릭 가산 정전 문의",
    "ollegim": "Vercel 배포 실패",
}


def run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="cp949",
        errors="replace",
        check=False,
    )


def stop_collection() -> None:
    ps = (
        "if (Get-ScheduledTask -TaskName 'Mailbot-Collect-10m' -ErrorAction SilentlyContinue) "
        "{ Disable-ScheduledTask -TaskName 'Mailbot-Collect-10m' | Out-Null; 'DISABLED Mailbot-Collect-10m' } "
        "else { 'NO_TASK Mailbot-Collect-10m' }"
    )
    result = run(["powershell", "-NoProfile", "-Command", ps])
    print("[수집 중지]", result.stdout.strip() or result.stderr.strip())
    print("  실행 중인 `python -m mailbot daemon`이 있으면 Ctrl+C로 멈춰 주세요.")
    print("  발표가 끝나면 `Enable-ScheduledTask -TaskName 'Mailbot-Collect-10m'`로 다시 켜면 돼요.")


def ensure_demo_config() -> tuple[Path, Path]:
    settings = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    demo_settings = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    demo_senders = demo_settings.get("demo_senders", {})
    db_path = DEMO_DIR / "demo.db"
    settings["paths"]["db"] = str(db_path)
    for account in settings["accounts"]:
        account["allowed_senders"] = list(account.get("allowed_senders", []))
        sender = demo_senders.get(account["id"])
        if sender and sender not in account["allowed_senders"]:
            account["allowed_senders"].append(sender)
    CONFIG_PATH.write_text(
        json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return CONFIG_PATH, db_path


def classify(eml: Path, account: str, config: Path, db: Path) -> dict:
    result = run(
        [
            sys.executable,
            "-m",
            "mailbot",
            "classify-file",
            str(eml),
            "--account",
            account,
            "--config",
            str(config),
            "--db",
            str(db),
            "--format",
            "json",
        ]
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return json.loads(result.stdout)


def make_draft(eml: Path, account: str, config: Path, db: Path) -> dict | None:
    result = run(
        [
            sys.executable,
            "-m",
            "mailbot",
            "draft-file",
            str(eml),
            "--account",
            account,
            "--config",
            str(config),
            "--db",
            str(db),
            "--format",
            "json",
        ]
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    data = json.loads(result.stdout)
    return data if data.get("allowed") else None


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="cp949", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="cp949", errors="replace")

    print("메일 분류·자동 답변 발표용 데모")
    print("실제 메일은 발송하지 않아요. 로컬 .eml만 처리해요.\n")
    stop_collection()

    config, db = ensure_demo_config()
    print(f"[데모 설정] {config.relative_to(ROOT)}")
    print(f"[데모 DB] {db.relative_to(ROOT)}\n")

    results = []
    for account, eml in EMAILS.items():
        print(f"===== {account} · {LABELS[account]} =====")
        print(f"파일: {eml.relative_to(ROOT)}")
        result = classify(eml, account, config, db)
        results.append((account, result))
        print(
            f"분류: {result['category']} / {result.get('subtype') or '-'} "
            f"(신뢰도 {result.get('confidence')})"
        )
        print(f"이유: {result.get('reason')}")
        if result.get("draft_eligible"):
            draft = make_draft(eml, account, config, db)
            if draft:
                print(f"초안: 생성됨 (예약 {draft.get('reservation_id')}, 상태 {draft['draft']['status']})")
                print("초안 본문:")
                print(draft["draft"]["text"])
                checks = draft["draft"].get("checks", [])
                passed = sum(1 for check in checks if check.get("passed"))
                print(f"검사: {passed}/{len(checks)} 통과")
                for check in checks:
                    mark = "통과" if check.get("passed") else "실패"
                    print(f"  - {check.get('name')}: {mark}")
            else:
                print("초안: 생성되지 않았어요.")
        else:
            print("초안: 보류: " + ", ".join(result.get("draft_block_reasons") or ["사유 없음"]))
        print()

    drafts = sum(1 for _, result in results if result.get("draft_eligible"))
    print("===== 요약 =====")
    print(f"처리: {len(results)}건, 초안 대상: {drafts}건, 보류: {len(results) - drafts}건")
    print("알림 규칙: 답장/작업/고위험/첨부 = tier 1(소리), 확인 필요 = tier 2(조용), 광고/일반 = 알림 없음")
    print("알림 테스트: `python -m mailbot auth-telegram --test` (토큰/채팅 ID 입력 후 1건 발송)")
    print("화면 시연: 웹 앱(http://127.0.0.1:8765)에서 같은 파일을 올려 확인해 보세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
