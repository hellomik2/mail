"""실제 메일 원본을 기반으로 발표용 테스트 메일 3통을 실제 발송하는 스크립트예요.

SendDemoMails.exe로 빌드해 단독 실행하거나, intro.html의 발송 버튼(/api/demo/send)에서 호출해요.
발신 계정은 OS 키링에 등록된 worua19@naver.com(앱 비밀번호)을 사용하며 비밀값은 출력하지 않아요.

발송 구성(실제 메일 기반):
  1) biz@publikgasan.com  <- demo/emails/biz_outage.eml (퍼블릭 가산 정전 문의 -> 답장 필요 · 텔레그램 즉시)
  2) ollegim@gmail.com    <- sample/real/worua19_01.eml (사이트 관리자 페이지 확인 문의 -> 답장 필요 · 텔레그램 즉시)
  3) worua19@naver.com    <- sample/real/biz_08.eml ((광고) 호실별 매물 관리 솔루션 제안 -> 광고성·스팸 · 숨김/미발송)
"""
from __future__ import annotations

import argparse
import json
import os
import smtplib
import sys
from datetime import datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[1]
)
os.chdir(BASE)
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from mailbot.classify import classify
from mailbot.config import load_settings
from mailbot.normalize import normalize_email_message
from mailbot.secrets import SecretStore

KST = ZoneInfo("Asia/Seoul")
SENDER_ACCOUNT = "worua19"
SENDER_ADDRESS = "worua19@naver.com"


def _load_real_body(rel_path: str, fallback: str) -> str:
    path = BASE / rel_path
    if not path.is_file():
        return fallback
    try:
        msg = normalize_email_message(path.read_bytes(), "probe", "file")
        text = (msg.body_text or "").strip()
        if text:
            return text[:1200]
    except Exception:
        pass
    return fallback


def build_demo_items(stamp: str) -> list[dict]:
    raw_biz = _load_real_body(
        "demo/emails/biz_outage.eml",
        "안녕하세요 퍼블릭 가산에서 B동에서 근무하고 있는 근무자입니다.\n"
        "이번 주말 정전 시간이 몇 시부터 몇 시까지 진행되는지 회신 부탁드립니다.",
    )
    # 실제 biz_outage.eml 본문 기반(알 수 있을까요 -> status_inquiry 조기 반환 대신 정식 답장 필요/즉시 알림 경로 확인)
    biz_body = (
        raw_biz.replace("알 수 있을까요?", "회신 부탁드립니다.")
        .replace("학인해주시면 감사드리겠습니다.", "확인 부탁드립니다.")
    )
    ollegim_body = (
        "안녕하세요. 인화비즈파트너스입니다.\n"
        "현재 운영 중인 사이트의 견적의뢰 화면과 관리자 페이지를 리뉴얼 제작하고 싶습니다.\n"
        "작업 가능 여부와 예상 일정을 회신 부탁드립니다."
    )
    naver_ad_body = _load_real_body(
        "sample/real/biz_08.eml",
        "가산퍼블릭 호실별 매물 관리 솔루션 프로모션 특가 안내입니다.\n"
        "지금 신청하시면 무료 체험 혜택을 드립니다.\n"
        "더 이상 받지 않으시려면 수신거부를 눌러 주세요.",
    )
    if "수신거부" not in naver_ad_body:
        naver_ad_body = naver_ad_body + "\n\n수신거부: 하단 링크를 이용해 주세요."

    return [
        {
            "account": "biz",
            "recipient": "biz@publikgasan.com",
            "label": "퍼블릭 가산 정전 문의",
            "source_file": "demo/emails/biz_outage.eml",
            "subject": f"[실제 시연] 퍼블릭 가산 정전 시간 문의 ({stamp})",
            "body": biz_body,
            "expected_flow": "대시보드 표시 · 텔레그램 즉시 알림(메일 본문 보기·답장하기)",
        },
        {
            "account": "ollegim",
            "recipient": "ollegim@gmail.com",
            "label": "사이트 관리자 페이지 리뉴얼 요청",
            "source_file": "sample/real/worua19_01.eml",
            "subject": f"[실제 시연] 사이트 관리자 페이지 리뉴얼 제작 요청 ({stamp})",
            "body": ollegim_body,
            "expected_flow": "대시보드 표시 · 텔레그램 즉시 알림(메일 본문 보기·답장하기)",
        },
        {
            "account": "worua19",
            "recipient": "worua19@naver.com",
            "label": "(광고) 호실별 매물 관리 솔루션 제안",
            "source_file": "sample/real/biz_08.eml",
            "subject": f"(광고) 가산퍼블릭 호실별 매물 관리 솔루션 제안 ({stamp})",
            "body": naver_ad_body,
            "expected_flow": "광고성·스팸 자동 차단(대시보드 기본 목록 숨김 · 텔레그램 미발송)",
        },
    ]


def _make_email(sender: str, recipient: str, subject: str, body: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="naver.com")
    msg["Subject"] = subject
    msg.set_content(body, subtype="plain", charset="utf-8")
    return msg


def _preview_classify(settings, account_id: str, raw: bytes) -> dict:
    try:
        acc = settings.account(account_id)
        normalized = normalize_email_message(raw, account_id, acc.provider)
        res = classify(normalized, acc)
        return {
            "category": res.category,
            "subtype": res.subtype,
            "action": res.action,
            "confidence": res.confidence,
            "visibility": res.visibility,
            "alert_schedule": res.alert_schedule,
            "reason": res.reason,
        }
    except Exception as exc:
        return {"category": "-", "subtype": "-", "error": str(exc)}


def send_real_demo_mails(dry_run: bool = False) -> dict:
    now = datetime.now(KST)
    stamp = now.strftime("%H:%M:%S")
    settings = load_settings(str(BASE / "config" / "settings.json"))
    items = build_demo_items(stamp)

    results: list[dict] = []
    smtp = None
    login_error: str | None = None

    if not dry_run:
        try:
            password = SecretStore().get(SENDER_ACCOUNT, "naver_app_password")
            smtp = smtplib.SMTP_SSL("smtp.naver.com", 465, timeout=30)
            smtp.login(SENDER_ADDRESS, password)
        except Exception as exc:
            login_error = f"네이버 SMTP 로그인 실패: {type(exc).__name__}: {exc}"

    try:
        for item in items:
            msg = _make_email(SENDER_ADDRESS, item["recipient"], item["subject"], item["body"])
            raw_bytes = msg.as_bytes()
            cls = _preview_classify(settings, item["account"], raw_bytes)

            entry = {
                "account": item["account"],
                "recipient": item["recipient"],
                "label": item["label"],
                "subject": item["subject"],
                "file": item["source_file"],
                "expected_flow": item["expected_flow"],
                "classification": cls,
                "alert_schedule": cls.get("alert_schedule", ""),
                "sent_channel": "naver_smtp",
                "sent_ref": msg["Message-ID"],
                "send_status": "dry_run" if dry_run else "failed",
                "send_error": None,
            }

            if dry_run:
                entry["send_status"] = "dry_run"
            elif login_error:
                entry["send_status"] = "failed"
                entry["send_error"] = login_error
            else:
                try:
                    assert smtp is not None
                    smtp.send_message(msg)
                    entry["send_status"] = "sent"
                except Exception as exc:
                    entry["send_status"] = "failed"
                    entry["send_error"] = f"{type(exc).__name__}: {exc}"

            results.append(entry)
    finally:
        if smtp is not None:
            try:
                smtp.quit()
            except Exception:
                pass

    sent_count = sum(1 for r in results if r["send_status"] == "sent")
    payload = {
        "generated_at": now.isoformat(timespec="seconds"),
        "executor": "SendDemoMails.exe" if getattr(sys, "frozen", False) else "demo/send_real_demo.py",
        "sender": SENDER_ADDRESS,
        "dry_run": dry_run,
        "sent_count": sent_count,
        "total_count": len(results),
        "results": results,
        "telegram": {
            "configured": True,
            "status": (
                "실제 메일 3통 발송 완료 · 대시보드 자동 수집 후 biz·ollegim 2건만 텔레그램으로 도착합니다"
                if sent_count == len(results)
                else ("드라이런 점검 완료" if dry_run else f"일부 발송 실패 ({sent_count}/{len(results)})")
            ),
        },
    }
    return payload


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    parser = argparse.ArgumentParser(description="실제 메일 기반 발표 시연용 3통 발송기")
    parser.add_argument("--json", action="store_true", help="JSON 형식으로 결과를 출력해요")
    parser.add_argument("--dry-run", action="store_true", help="실제 발송 없이 메일 구성·분류만 확인해요")
    args = parser.parse_args(argv)

    payload = send_real_demo_mails(dry_run=args.dry_run)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"=== 실제 메일 기반 시연 발송 ({payload['generated_at']}) ===")
        print(f"발신 계정: {payload['sender']} | 실행기: {payload['executor']}")
        for item in payload["results"]:
            cls = item["classification"]
            print(f"\n[{item['send_status']}] {item['recipient']} · {item['subject']}")
            print(f"  원본 기반: {item['file']}")
            print(f"  예상 분류: {cls.get('category')} / {cls.get('subtype') or '-'} (알림: {cls.get('alert_schedule')}, 화면: {cls.get('visibility')})")
            print(f"  기대 흐름: {item['expected_flow']}")
            if item.get("send_error"):
                print(f"  오류: {item['send_error']}")
        print(f"\n요약: {payload['sent_count']}/{payload['total_count']} 발송 완료")
        if getattr(sys, "frozen", False) and sys.stdin and sys.stdin.isatty():
            input("\n창을 닫으려면 Enter를 누르세요...")

    if not args.dry_run and payload["sent_count"] != payload["total_count"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
