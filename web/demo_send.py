"""발표 데모용 메일 분류/알림 흐름.

Gmail·네이버 메일을 분류해서 3단계 알림(즉시/오전7시 리스트업/오전6시 알림)으로 구분해요.
초안 작성과 실제 발송은 하지 않아요.
"""

from __future__ import annotations

import html
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from mailbot.storage import connect, init_db
from mailbot.telegram_notify import send_telegram

ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = ROOT / "demo"
CONFIG_PATH = DEMO_DIR / "demo-settings.json"
DB_PATH = DEMO_DIR / "demo.db"
LOG_PATH = DEMO_DIR / "demo-log.json"

ITEMS = (
    {
        "key": "worua19",
        "account": "worua19",
        "file": "demo/emails/worua19_pinhub.eml",
        "label": "핀허브 물권 자료 전달",
    },
    {
        "key": "biz",
        "account": "biz",
        "file": "demo/emails/biz_outage.eml",
        "label": "퍼블릭 가산 정전 문의",
    },
    {
        "key": "ollegim",
        "account": "ollegim",
        "file": "demo/emails/ollegim_vercel_failure.eml",
        "label": "Vercel 배포 실패",
    },
)


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "mailbot", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="cp949",
        errors="replace",
        check=False,
    )


def _ensure_db() -> None:
    connection = connect(str(DB_PATH))
    try:
        init_db(connection)
    finally:
        connection.close()


def _classify(item: dict) -> dict:
    result = _run(
        [
            "classify-file",
            str(ROOT / item["file"]),
            "--account",
            item["account"],
            "--config",
            str(CONFIG_PATH),
            "--db",
            str(DB_PATH),
            "--format",
            "json",
        ]
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return json.loads(result.stdout)


def _telegram_summary(
    results: list[dict],
    bot_token: str,
    chat_id: str,
    dashboard_url: str,
) -> dict:
    if not bot_token or not chat_id:
        return {"configured": False, "status": "텔레그램 미설정"}

    lines = ["📮 <b>발표 데모 결과</b>", ""]
    for item in results:
        label = html.escape(item["label"])
        alert = item.get("classification", {}).get("alert_schedule", "")
        if alert == "immediate":
            lines.append(f"• <b>{html.escape(item['account'])}</b> {label}: <b>즉시 알림</b>")
        elif alert == "listup_7am":
            lines.append(f"• <b>{html.escape(item['account'])}</b> {label}: 오전 7시 리스트업")
        elif alert == "notify_6am":
            lines.append(f"• <b>{html.escape(item['account'])}</b> {label}: 오전 6시 알림")
        else:
            lines.append(f"• <b>{html.escape(item['account'])}</b> {label}: 알림 없음")
    lines.append("")
    lines.append(f"대시보드: {html.escape(dashboard_url or 'http://127.0.0.1:8765')}")
    reply_markup = {
        "inline_keyboard": [
            [{"text": "📊 대시보드 열기", "url": dashboard_url or "http://127.0.0.1:8765"},
             {"text": "📧 Gmail 답장", "url": "https://mail.google.com/mail/?extsrc=mailto&to=test@example.com&su=Re: 데모 테스트"}]
        ]
    }
    result = send_telegram(bot_token, chat_id, "\n".join(lines), False, reply_markup=reply_markup)
    if "ok" in result:
        return {"configured": True, "status": "발송 완료"}
    return {"configured": True, "status": "발송 실패", "error": str(result.get("error"))}


def run_demo_send(bot_token: str = "", chat_id: str = "", dashboard_url: str = "") -> dict:
    _ensure_db()
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    results: list[dict] = []

    for item in ITEMS:
        classification = _classify(item)
        alert_schedule = classification.get("alert_schedule", "")
        entry = {
            "account": item["account"],
            "label": item["label"],
            "file": item["file"],
            "classification": classification,
            "send_status": "분류 완료",
            "alert_schedule": alert_schedule,
            "sent_file": None,
            "sent_ref": None,
            "sent_channel": None,
            "send_error": None,
        }
        results.append(entry)

    telegram = _telegram_summary(results, bot_token, chat_id, dashboard_url)
    log = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "results": results,
        "telegram": telegram,
    }
    LOG_PATH.write_text(json.dumps(log, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return log


def render_demo_html(log: dict) -> str:
    results = log.get("results") or []
    telegram = log.get("telegram") or {}
    items = []
    for item in results:
        classification = item.get("classification") or {}
        alert = item.get("alert_schedule", "") or classification.get("alert_schedule", "")
        if alert == "immediate":
            status = "<span style='color:#14532d'>즉시 알림</span>"
        elif alert == "listup_7am":
            status = "<span style='color:#7c2d12'>오전 7시 리스트업</span>"
        elif alert == "notify_6am":
            status = "<span style='color:#7c2d12'>오전 6시 알림</span>"
        else:
            status = "<span style='color:#5b6472'>알림 없음</span>"
        items.append(
            "<div style='padding:12px 14px;border:1px solid #d7dbe2;border-radius:8px;margin-top:8px'>"
            f"<strong style='font-size:15px'>{html.escape(item.get('account', ''))} · {html.escape(item.get('label', ''))}</strong>"
            f"<p style='margin:4px 0'>분류: {html.escape(str(classification.get('category') or '-'))} / "
            f"{html.escape(str(classification.get('subtype') or '-'))}</p>"
            f"<p style='margin:4px 0'>알림: {status}</p>"
            f"<p style='margin:4px 0;color:#5b6472'>신뢰도: {classification.get('confidence', '-')}</p>"
            "</div>"
        )
    telegram_text = (
        html.escape(str(telegram.get("status", "")))
        if telegram.get("configured")
        else "텔레그램 미설정"
    )
    return """<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>데모 발송 결과</title>
<style>
  body { margin: 0; padding: 40px 24px; color: #1b1f27; background: #fff;
         font-family: "Malgun Gothic", "Apple SD Gothic Neo", sans-serif; line-height: 1.6; }
  main { max-width: 900px; margin: 0 auto; }
  h1 { margin: 0 0 8px; font-size: 28px; }
  .muted { color: #5b6472; }
  .item { padding: 12px 14px; border: 1px solid #d7dbe2; border-radius: 8px; margin-top: 8px; }
  .back { display: inline-block; margin-top: 24px; color: #2456a6; }
</style>
</head>
<body>
<main>
  <h1>데모 분류 결과</h1>
  <p class="muted">메일을 분류해서 3단계 알림으로 구분했어요. 초안 작성과 실제 발송은 하지 않아요.</p>
  """ + "\n".join(items) + f"""
  <p style="margin-top:18px"><strong>텔레그램</strong><br>{telegram_text}</p>
  <a class="back" href="/talk/intro.html">소개 페이지로 돌아가기</a>
</main>
</body>
</html>"""


def read_demo_result() -> dict:
    if LOG_PATH.is_file():
        return json.loads(LOG_PATH.read_text(encoding="utf-8"))
    return {
        "generated_at": None,
        "results": [],
        "telegram": {"configured": False, "status": "아직 실행하지 않았어요"},
    }
