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


DEMO_DIGEST_SLOTS: dict[str, dict] = {
    "am7": {
        "slot": "am7",
        "slot_label": "오전 7시 리스트업",
        "subtitle": "출근 전 확인할 메일",
        "time_suffix": "07:00 기준",
        "excluded_spam_count": 14,
        "items": [
            {"account": "biz", "category": "확인 필요", "subject": "가산 퍼블릭 B동 12층 공실 매물 등록 알림", "sender": "매물플랫폼 알림", "received_time": "06:42"},
            {"account": "biz", "category": "답장 필요", "subject": "주차 정기권 추가 신청 가능 여부 문의", "sender": "입주사 총무팀", "received_time": "06:15"},
            {"account": "ollegim", "category": "작업 필요", "subject": "관리자 페이지 견적서 PDF 다운로드 오류 확인 요청", "sender": "웹 운영 담당", "received_time": "05:50"},
            {"account": "biz", "category": "확인 필요", "subject": "4월 관리비 고지서 사전 확인 안내", "sender": "퍼블릭 관리사무소", "received_time": "05:20"},
            {"account": "worua19", "category": "확인 필요", "subject": "조달청 입찰 공고 마감 D-2 알림", "sender": "나라장터 알림", "received_time": "04:30"},
            {"account": "biz", "category": "답장 필요", "subject": "A동 9층 전용 42평 현장 투어 일정 문의", "sender": "임차 문의 고객", "received_time": "00:48"},
            {"account": "ollegim", "category": "확인 필요", "subject": "도메인 SSL 인증서 자동 갱신 완료 안내", "sender": "호스팅 보안센터", "received_time": "어제 23:40"},
            {"account": "worua19", "category": "작업 필요", "subject": "법인 인감 변경 등기 구비서류 목록 정리 요청", "sender": "행정 의뢰 고객", "received_time": "어제 22:55"},
            {"account": "biz", "category": "답장 필요", "subject": "지식산업센터 냉난방 연장 가동 신청 방법 문의", "sender": "B동 입주 대표", "received_time": "어제 21:30"},
            {"account": "ollegim", "category": "확인 필요", "subject": "월간 트래픽·문의 유입 요약 리포트", "sender": "웹 분석 알림", "received_time": "어제 20:10"},
        ],
    },
    "pm7": {
        "slot": "pm7",
        "slot_label": "오후 7시 리스트업",
        "subtitle": "퇴근 전 마감 정리",
        "time_suffix": "19:00 기준",
        "excluded_spam_count": 19,
        "items": [
            {"account": "biz", "category": "답장 필요", "subject": "A동 804호 임대차 계약서 특약 문구 확인 요청", "sender": "협력 중개법인", "received_time": "18:35"},
            {"account": "ollegim", "category": "작업 필요", "subject": "메인 페이지 모바일 상단 배너 교체 요청", "sender": "웹 운영 담당", "received_time": "17:50"},
            {"account": "biz", "category": "확인 필요", "subject": "주말 전기실 정기점검 정전 일정 확정 공지", "sender": "시설관리팀", "received_time": "17:12"},
            {"account": "worua19", "category": "답장 필요", "subject": "조달 제안서 실적증명원 보완 제출 기한 문의", "sender": "수요기관 담당자", "received_time": "16:40"},
            {"account": "biz", "category": "작업 필요", "subject": "C동 드라이브인 호실 시세표 업데이트 요청", "sender": "매물 관리팀", "received_time": "15:55"},
            {"account": "ollegim", "category": "답장 필요", "subject": "견적의뢰 폼 알림 수신 메일 주소 변경 문의", "sender": "고객사 담당자", "received_time": "15:10"},
            {"account": "biz", "category": "확인 필요", "subject": "세금계산서 전자발행 완료 안내 (임대 관리)", "sender": "회계 정산팀", "received_time": "14:25"},
            {"account": "ollegim", "category": "작업 필요", "subject": "문의 게시판 스팸 차단 필터 점검 요청", "sender": "사이트 관리자", "received_time": "13:48"},
            {"account": "worua19", "category": "확인 필요", "subject": "행정사 협회 월간 실무 교육 일정 안내", "sender": "행정사협회", "received_time": "13:05"},
            {"account": "biz", "category": "확인 필요", "subject": "지하 2층 화물 엘리베이터 보수 완료 공유", "sender": "퍼블릭 관리사무소", "received_time": "11:40"},
        ],
    },
}


def send_demo_digest(
    bot_token: str,
    chat_id: str,
    slot: str = "both",
    settings=None,
    dashboard_url: str = "",
    opener=None,
) -> dict:
    """오전 7시 / 오후 7시 10건 리스트업 테스트 메시지를 텔레그램으로 발송해요."""
    from mailbot.telegram_notify import (
        build_listup_digest_markup,
        build_listup_digest_text,
        send_telegram,
    )

    now = datetime.now().astimezone()
    date_label = now.strftime("%Y-%m-%d")

    if slot == "both":
        targets = ["am7", "pm7"]
    elif slot in DEMO_DIGEST_SLOTS:
        targets = [slot]
    else:
        return {
            "ok": False,
            "error": "slot은 am7, pm7, both 중 하나여야 해요.",
            "sent": [],
        }

    if not bot_token or not chat_id:
        return {
            "ok": False,
            "error": "텔레그램 토큰이 키링에 등록되지 않았어요.",
            "sent": [],
        }

    markup = build_listup_digest_markup(settings=settings)
    sent_entries: list[dict] = []
    all_ok = True

    for key in targets:
        spec = DEMO_DIGEST_SLOTS[key]
        text = build_listup_digest_text(
            slot_label=spec["slot_label"],
            subtitle=spec["subtitle"],
            timestamp_label=f"{date_label} {spec['time_suffix']}",
            items=spec["items"],
            excluded_spam_count=spec["excluded_spam_count"],
            dashboard_url=dashboard_url or "http://127.0.0.1:8765",
        )
        res = send_telegram(
            bot_token,
            chat_id,
            text,
            disable_notification=False,
            reply_markup=markup,
            opener=opener,
        )
        ok = "ok" in res
        if not ok:
            all_ok = False
        sent_entries.append(
            {
                "slot": key,
                "slot_label": spec["slot_label"],
                "count": len(spec["items"]),
                "excluded_spam_count": spec["excluded_spam_count"],
                "ok": ok,
                "error": None if ok else res.get("error"),
                "items": spec["items"],
            }
        )

    return {
        "ok": all_ok,
        "slot": slot,
        "generated_at": now.isoformat(timespec="seconds"),
        "sent": sent_entries,
    }
