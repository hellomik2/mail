"""발표 시연용 실제 테스트 메일 3통 발송 연동 모듈.

intro.html의 발송 버튼(/api/demo/send, /demo/send)을 누르면
프로젝트 루트의 SendDemoMails.exe --json(없으면 demo/send_real_demo.py --json)을 실행해
실제 메일 3통(biz 답장 필요 · ollegim 작업 필요 · worua19 광고)을 발송하고 결과를 demo/demo-log.json에 기록해요.
"""

from __future__ import annotations

import html
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[1]
)
DEMO_DIR = ROOT / "demo"
LOG_PATH = DEMO_DIR / "demo-log.json"
SENDER_EXE = ROOT / "SendDemoMails.exe"
SENDER_SCRIPT = DEMO_DIR / "send_real_demo.py"


def _invoke_sender(dry_run: bool = False) -> dict:
    extra = ["--json"]
    if dry_run:
        extra.append("--dry-run")

    if SENDER_EXE.is_file():
        cmd = [str(SENDER_EXE), *extra]
    elif SENDER_SCRIPT.is_file() and not getattr(sys, "frozen", False):
        cmd = [sys.executable, "-B", str(SENDER_SCRIPT), *extra]
    else:
        return {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "executor": "missing",
            "sent_count": 0,
            "total_count": 3,
            "results": [],
            "error": "SendDemoMails.exe를 찾지 못했어요. 프로젝트 루트에 SendDemoMails.exe를 두세요.",
            "telegram": {"configured": False, "status": "발송 실행기 없음"},
        }

    proc = subprocess.run(
        cmd,
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    stdout = (proc.stdout or "").strip()
    if stdout:
        try:
            data = json.loads(stdout)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    err_detail = (proc.stderr or stdout or f"종료 코드 {proc.returncode}").strip()[:400]
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "executor": Path(cmd[0]).name,
        "sent_count": 0,
        "total_count": 3,
        "results": [],
        "error": f"발송 실행 실패: {err_detail}",
        "telegram": {"configured": False, "status": "발송 실패"},
    }


def run_demo_send(
    bot_token: str = "",
    chat_id: str = "",
    dashboard_url: str = "",
    dry_run: bool = False,
) -> dict:
    DEMO_DIR.mkdir(parents=True, exist_ok=True)
    log = _invoke_sender(dry_run=dry_run)
    if "telegram" not in log:
        log["telegram"] = {
            "configured": bool(bot_token and chat_id),
            "status": "자동 수집 후 업무 2건이 텔레그램으로 도착합니다"
            if (bot_token and chat_id)
            else "텔레그램 미설정",
        }
    LOG_PATH.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return log


def render_demo_html(log: dict) -> str:
    results = log.get("results") or []
    telegram = log.get("telegram") or {}
    items = []
    for item in results:
        classification = item.get("classification") or {}
        send_status = item.get("send_status", "")
        if send_status == "sent":
            status_html = "<span style='color:#14532d;font-weight:700'>실제 발송 완료</span>"
        elif send_status == "dry_run":
            status_html = "<span style='color:#2456a6;font-weight:700'>점검 완료(미발송)</span>"
        else:
            status_html = "<span style='color:#b91c1c;font-weight:700'>발송 실패</span>"
        err_html = (
            f"<p style='margin:4px 0;color:#b91c1c'>{html.escape(str(item.get('send_error')))}</p>"
            if item.get("send_error")
            else ""
        )
        items.append(
            "<div style='padding:12px 14px;border:1px solid #d7dbe2;border-radius:8px;margin-top:8px'>"
            f"<strong style='font-size:15px'>{html.escape(str(item.get('recipient') or item.get('account', '')))} · "
            f"{html.escape(str(item.get('label', '')))}</strong>"
            f"<p style='margin:4px 0'>상태: {status_html}</p>"
            f"<p style='margin:4px 0'>예상 분류: {html.escape(str(classification.get('category') or '-'))} / "
            f"{html.escape(str(classification.get('subtype') or '-'))}</p>"
            f"<p style='margin:4px 0;color:#5b6472'>기대 흐름: {html.escape(str(item.get('expected_flow') or '-'))}</p>"
            f"{err_html}"
            "</div>"
        )
    telegram_text = html.escape(str(telegram.get("status", "대기 중")))
    err_top = (
        f"<p style='color:#b91c1c;font-weight:700'>{html.escape(str(log.get('error')))}</p>"
        if log.get("error")
        else ""
    )
    return (
        """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>실제 테스트 메일 발송 결과</title>
<style>
  body { margin: 0; padding: 40px 24px; color: #1b1f27; background: #fff;
         font-family: "Malgun Gothic", "Apple SD Gothic Neo", sans-serif; line-height: 1.6; }
  main { max-width: 900px; margin: 0 auto; }
  h1 { margin: 0 0 8px; font-size: 28px; }
  .muted { color: #5b6472; }
  .links { margin-top: 24px; display: flex; gap: 16px; }
  .links a { color: #2456a6; font-weight: 700; }
</style>
</head>
<body>
<main>
  <h1>실제 테스트 메일 발송 결과</h1>
  <p class="muted">실행기: """
        + html.escape(str(log.get("executor") or "SendDemoMails.exe"))
        + " · 시각: "
        + html.escape(str(log.get("generated_at") or "-"))
        + """</p>
  """
        + err_top
        + "\n".join(items)
        + f"""
  <p style="margin-top:18px"><strong>수집·텔레그램 안내</strong><br>{telegram_text}</p>
  <div class="links">
    <a href="/">대시보드에서 실시간 수집 보기 →</a>
    <a href="/talk/intro.html">소개 페이지로 돌아가기</a>
  </div>
</main>
</body>
</html>"""
    )


def read_demo_result() -> dict:
    if LOG_PATH.is_file():
        return json.loads(LOG_PATH.read_text(encoding="utf-8"))
    return {
        "generated_at": None,
        "results": [],
        "telegram": {"configured": True, "status": "아직 발송하지 않았어요"},
    }
