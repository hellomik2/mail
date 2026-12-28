from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, replace
from pathlib import Path

from .allowlist import compare as compare_address_book
from .allowlist import read_address_book, sync as sync_address_book
from .calibrate import format_report, run_calibration
from .classify import classify
from .collector import run_once
from .config import ConfigError, load_settings
from .draft import (
    STATUS_CANCELLED,
    approve_draft as approve_draft_record,
    cancel_draft as cancel_draft_record,
    create_draft,
    load_draft_policy,
)
from .draft_quota import QuotaLimits
from .doctor import run_doctor
from .google_oauth import OAuthError, import_client_json, run_local_oauth_flow
from .normalize import normalize_email_message
from .scheduler import daemon
from .secrets import CredentialError, MissingCredential, SecretStore
from .shadow import build_shadow_report, format_shadow_report
from .storage import connect, init_db, record_human_time
from .telegram_notify import send_telegram


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="mailbot", description="메일 분류·답변 준비 도우미(자동 발송 없음)")
    parser.add_argument("--config", default="config/settings.json", help="설정 JSON 경로")
    parser.add_argument("--db", default=None, help="SQLite 경로(없으면 설정의 paths.db)")
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_once_parser = subparsers.add_parser("run-once", help="한 번 수집하고 분류해요(발송 없음)")
    run_once_parser.add_argument("--account", help="지정한 계정 1개만 파일럿 수집해요")
    run_once_parser.add_argument("--shadow", action="store_true", help="그림자 모드로 수집·분류와 처리시간만 기록해요(초안 생성 없음)")
    run_once_parser.add_argument("--include-filtered", action="store_true", help="개인·광고성 결과도 표시해요")
    run_once_parser.add_argument("--draft-candidates", action="store_true", help="새로 분류한 메일의 초안 후보를 판정해 보여줘요(예약·생성 없음)")
    run_once_parser.add_argument("--allow-env-secrets", action="store_true", help="테스트용 환경변수 자격증명 허용")

    daemon_parser = subparsers.add_parser("daemon", help="10분 간격으로 계속 확인해요(발송 없음)")
    daemon_parser.add_argument("--shadow", action="store_true", help="그림자 모드로 실행해요")
    daemon_parser.add_argument("--include-filtered", action="store_true")
    daemon_parser.add_argument("--allow-env-secrets", action="store_true")

    file_parser = subparsers.add_parser("classify-file", help=".eml 한 통을 분류해 보여줘요(저장·발송 없음)")
    file_parser.add_argument("path")
    file_parser.add_argument("--account", help="계정 ID. 없으면 수신 주소로 찾아요")
    file_parser.add_argument("--format", choices=("text", "json"), default="text")

    draft_parser = subparsers.add_parser("draft-file", help=".eml 한 통으로 초안을 만들어요(발송 없음)")
    draft_parser.add_argument("path")
    draft_parser.add_argument("--account", help="계정 ID. 없으면 수신 주소로 찾아요")
    draft_parser.add_argument("--policy", default="config/draft_policy.json", help="초안 정책 JSON 경로")
    draft_parser.add_argument("--format", choices=("text", "json"), default="text")
    draft_parser.add_argument("--approve", action="store_true", help="생성 후 예약을 승인 상태로 바꿔요(자동 발송 아님)")
    draft_parser.add_argument("--cancel", action="store_true", help="생성 후 예약을 취소해요")

    stats_parser = subparsers.add_parser("stats", help="저장된 최소 메타데이터와 감사 로그 수를 보여줘요")

    allow_parser = subparsers.add_parser("allowlist", help="주소록 CSV와 설정 발신자 목록을 확인하거나 동기화해요")
    allow_parser.add_argument("--address-book", default="config/address_book.csv")
    allow_parser.add_argument("--sync", action="store_true", help="주소록의 승인된 발신자를 설정에 반영해요")
    allow_parser.add_argument("--dry-run", action="store_true", help="동기화 미리보기만 해요")

    calibrate_parser = subparsers.add_parser("calibrate", help="라벨 시트와 분류 결과를 비교해요")
    calibrate_parser.add_argument("--labels", default="sample/labels.csv")
    calibrate_parser.add_argument("--strict", action="store_true", help="불일치가 있으면 종료 코드를 1로 해요")

    doctor_parser = subparsers.add_parser("doctor", help="계정별 키링 자격증명 존재 여부를 확인해요(비밀 값은 표시하지 않아요)")
    doctor_parser.add_argument("--allow-env-secrets", action="store_true", help="테스트용 환경변수 자격증명 허용")

    auth_gmail_parser = subparsers.add_parser(
        "auth-gmail",
        help="Gmail 읽기 전용 OAuth 토큰과 리프레시 토큰을 받아 OS 키링에 저장해요",
    )
    auth_gmail_parser.add_argument("--account", required=True, help="인증할 Gmail 계정 ID(예: biz, ollegim)")
    auth_gmail_parser.add_argument("--client-json", help="Google Cloud 데스크톱 OAuth 클라이언트 JSON 경로(최초 1회 키링 등록)")
    auth_gmail_parser.add_argument("--no-browser", action="store_true", help="브라우저 자동 열기 없이 인증 URL만 출력해요")
    auth_gmail_parser.add_argument("--timeout", type=int, default=300, help="브라우저 동의 대기 시간(초)")

    shadow_report_parser = subparsers.add_parser(
        "shadow-report",
        help="그림자 모드 실행 안정성과 처리시간·사람 시간 측정 결과를 요약해요",
    )
    shadow_report_parser.add_argument("--days", type=int, default=7, help="집계 기간(일)")
    shadow_report_parser.add_argument("--format", choices=("text", "json"), default="text")

    log_time_parser = subparsers.add_parser(
        "log-time",
        help="하루 메일 확인·답장에 쓴 사람 시간(분)을 기록해요(1주 기준선·평가 실측용)",
    )
    log_time_parser.add_argument("--minutes", type=float, required=True, help="소요 시간(분)")
    log_time_parser.add_argument("--phase", choices=("baseline", "evaluation"), default="evaluation")
    log_time_parser.add_argument("--date", default=None, help="날짜 YYYY-MM-DD (기본값: 오늘 KST)")
    log_time_parser.add_argument("--note", default="", help="간단 메모(개인정보 제외)")

    auth_telegram_parser = subparsers.add_parser(
        "auth-telegram",
        help="텔레그램 봇 토큰과 채팅 ID를 OS 키링에 저장하고 선택 테스트 알림을 발송해요",
    )
    auth_telegram_parser.add_argument("--bot-token", help="텔레그램 봇 토큰(보안상 콘솔 출력 안 됨)")
    auth_telegram_parser.add_argument("--chat-id", help="알림 받을 채팅 ID")
    auth_telegram_parser.add_argument("--test", action="store_true", help="저장 후 테스트 알림 1건 발송")

    for name in ("run-once", "daemon", "classify-file", "draft-file", "stats", "allowlist", "calibrate", "doctor", "auth-gmail", "auth-telegram", "shadow-report", "log-time"):
        subparsers.choices[name].add_argument("--config", default=argparse.SUPPRESS)
        subparsers.choices[name].add_argument("--db", default=argparse.SUPPRESS)

    return parser


def _settings_and_db(args: argparse.Namespace):
    settings = load_settings(args.config)
    db_path = args.db or settings.paths.get("db") or "data/mailbot.db"
    connection = connect(db_path)
    init_db(connection)
    return settings, connection


def _db_path(args: argparse.Namespace, settings) -> str:
    return args.db or settings.paths.get("db") or "data/mailbot.db"


def _print_result(result, include_filtered: bool) -> None:
    if result.visibility == "none" and not include_filtered:
        return
    print(f"[{result.category}] {result.sender} | {result.subject}")
    print(f"  근거: {result.reason}")
    if result.subtype:
        print(f"  구분: {result.subtype}")
    if result.action:
        print(f"  다음 행동: {result.action}")
    if result.draft_eligible:
        print("  초안: 허용 수신자·저위험 확인 가능(상한·생성 단계는 다음 단계)")
    else:
        blocked = ", ".join(result.draft_block_reasons) or "없음"
        print(f"  초안 보류: {blocked}")


def _cmd_run_once(args: argparse.Namespace) -> int:
    settings, connection = _settings_and_db(args)
    secrets = SecretStore(allow_env=args.allow_env_secrets)
    account_ids: tuple[str, ...] | None = None
    if getattr(args, "account", None):
        try:
            settings.account(args.account)
        except KeyError as exc:
            connection.close()
            raise ConfigError(f"설정에 없는 계정 ID예요: {args.account}") from exc
        account_ids = (args.account,)
    mode = "shadow" if getattr(args, "shadow", False) else "normal"
    try:
        outcome = run_once(
            settings,
            connection,
            secrets,
            include_filtered=args.include_filtered,
            draft_candidates=args.draft_candidates,
            account_ids=account_ids,
            mode=mode,
        )
    finally:
        connection.close()

    print(
        f"수집 실행({outcome.mode}): 새 처리 {len(outcome.processed)}건, 중복 {outcome.duplicates}건, "
        f"실패 {len(outcome.failures)}건, 소요 {outcome.duration_ms}ms"
    )
    for account, status in outcome.account_status.items():
        print(f"  계정 {account}: {status}")
    for result in outcome.all_results:
        _print_result(result, args.include_filtered)
    if args.draft_candidates:
        print("초안 후보(예약·생성 없음):")
        visible = [
            item
            for item in outcome.draft_candidates
            if item.result.visibility != "none" or args.include_filtered
        ]
        if not visible:
            print("  표시할 후보가 없어요.")
        for item in visible:
            print(f"  [{'허용' if item.allowed else '보류'}] {item.result.sender} | {item.result.subject}")
            if item.allowed:
                print("    현재 상한 기준 가능(예약은 하지 않아요)")
            else:
                print(f"    사유: {', '.join(item.reasons)}")
    print("자동 발송은 하지 않아요. 화면에서 확인한 뒤 원래 계정에서 직접 보내요.")
    return 0


def _cmd_daemon(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    secrets = SecretStore(allow_env=args.allow_env_secrets)
    mode = "shadow" if getattr(args, "shadow", False) else "normal"
    daemon(settings, _db_path(args, settings), secrets, include_filtered=args.include_filtered, mode=mode)
    return 0


def _resolve_account(settings, message) -> str:
    for account in settings.accounts:
        if any(recipient.lower() == account.address.lower() for recipient in message.recipients):
            return account.id
    raise ConfigError(
        "수신 주소와 일치하는 계정이 없어요. --account로 계정 ID를 지정해요."
    )


def _cmd_classify_file(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    raw = Path(args.path).read_bytes()
    account_id = args.account
    if not account_id:
        probe = normalize_email_message(raw, "probe", "file")
        account_id = _resolve_account(settings, probe)
    message = normalize_email_message(raw, account_id, "file")
    account = settings.account(account_id)
    result = classify(message, account)

    if args.format == "json":
        print(json.dumps(asdict(result), ensure_ascii=False, indent=2, default=str))
    else:
        _print_result(result, include_filtered=True)
        print(f"  메시지 ID: {result.message_id}")
        print(f"  계정: {account_id}")
    return 0


def _cmd_draft_file(args: argparse.Namespace) -> int:
    if args.approve and args.cancel:
        print("설정 오류: --approve와 --cancel은 함께 쓸 수 없어요.", file=sys.stderr)
        return 2
    settings = load_settings(args.config)
    policy = load_draft_policy(args.policy)
    connection = connect(_db_path(args, settings))
    init_db(connection)
    try:
        raw = Path(args.path).read_bytes()
        account_id = args.account
        if not account_id:
            probe = normalize_email_message(raw, "probe", "file")
            account_id = _resolve_account(settings, probe)
        message = normalize_email_message(raw, account_id, "file")
        account = settings.account(account_id)
        result = classify(message, account)
        limits = QuotaLimits(
            per_account=int(settings.limits["drafts_per_account_per_day"]),
            total=int(settings.limits["drafts_total_per_day"]),
        )
        outcome = create_draft(connection, account, message, result, policy, limits=limits)
        if args.cancel and outcome.allowed and outcome.draft is not None:
            cancelled = cancel_draft_record(connection, outcome.draft)
            outcome = replace(outcome, allowed=False, draft=replace(cancelled, text=""))
        elif args.approve and outcome.allowed and outcome.draft is not None:
            outcome = replace(outcome, draft=approve_draft_record(connection, outcome.draft))

        if args.format == "json":
            print(json.dumps(asdict(outcome), ensure_ascii=False, indent=2, default=str))
            cancelled = outcome.draft is not None and outcome.draft.status == STATUS_CANCELLED
            return 0 if outcome.allowed or cancelled else 3

        if not outcome.allowed or outcome.draft is None:
            if outcome.draft is not None and outcome.draft.status == STATUS_CANCELLED:
                print(f"[{STATUS_CANCELLED}] {result.category} | {result.subject}")
                print("예약을 취소해 슬롯을 비웠어요. 자동 발송은 하지 않아요.")
                return 0
            print("초안 보류: " + ", ".join(outcome.reasons))
            return 3

        draft = outcome.draft
        print(f"[{draft.status}] {result.category} | {result.subject}")
        print(draft.text)
        print("원문 근거:")
        for item in draft.evidence:
            print(f"  - {item}")
        print("검사: " + ", ".join(f"{check.name}={'통과' if check.passed else '실패'}" for check in draft.checks))
        print(f"상한 예약: {draft.reservation_id}, 상태: {draft.status}, 템플릿: {draft.template_name or '없음'}")
        print("자동 발송은 하지 않아요. 화면에서 확인한 뒤 원래 계정에서 직접 보내요.")
        return 0
    finally:
        connection.close()


def _cmd_allowlist(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    entries = read_address_book(args.address_book)
    difference = compare_address_book(settings, entries)

    if args.sync:
        result = sync_address_book(args.config, entries, dry_run=args.dry_run)
        state = "미리보기" if not result["written"] else "동기화"
        print(f"{state} 완료: 계정별 허용 발신자")
        print(json.dumps(result["accounts"], ensure_ascii=False, indent=2))
        if not result["written"]:
            print("실제 파일에 쓰지 않았어요. --dry-run 없이 다시 실행하면 저장해요.")
    else:
        print("주소록에만 있고 설정에는 없는 발신자:")
        for sender in difference["missing_in_settings"] or ["없음"]:
            print(f"  {sender}")
        print("설정에만 있고 주소록에는 없는 발신자:")
        for sender in difference["extra_in_settings"] or ["없음"]:
            print(f"  {sender}")
    return 0


def _cmd_calibrate(args: argparse.Namespace) -> int:
    report = run_calibration(args.labels, args.config)
    print(format_report(report))
    if not report.complete:
        return 2
    if report.missed_important or report.ad_leakage:
        return 1
    if args.strict and report.mismatches:
        return 1
    return 0


def _cmd_auth_gmail(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    try:
        account = settings.account(args.account)
    except KeyError as exc:
        raise ConfigError(f"설정에 없는 계정 ID예요: {args.account}") from exc
    if account.provider != "gmail":
        raise ConfigError(f"'{account.id}' 계정은 Gmail이 아니에요({account.provider}).")
    secret_store = SecretStore()
    if args.client_json:
        masked = import_client_json(args.client_json, secret_store)
        print(f"OAuth 클라이언트를 키링에 저장했어요({masked}).")
    try:
        meta = run_local_oauth_flow(
            account_id=account.id,
            account_address=account.address,
            secret_store=secret_store,
            open_browser=not args.no_browser,
            timeout_seconds=args.timeout,
        )
    except OAuthError as exc:
        print(f"OAuth 인증 실패: {exc}", file=sys.stderr)
        return 1
    print(
        f"계정 '{account.id}' ({account.address}) Gmail 읽기 전용 토큰 저장 완료 "
        f"(만료: {meta['expires_at']}, refresh_token={meta['has_refresh_token']})."
    )
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    results = run_doctor(settings, SecretStore(allow_env=args.allow_env_secrets))
    all_ok = True
    for account, status, key in results:
        print(f"{account}: {status} ({key})")
        if account != "telegram":
            all_ok = all_ok and status == "OK"
    return 0 if all_ok else 1


def _cmd_shadow_report(args: argparse.Namespace) -> int:
    settings, connection = _settings_and_db(args)
    try:
        report = build_shadow_report(connection, days=args.days)
    finally:
        connection.close()
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_shadow_report(report))
    return 0


def _cmd_log_time(args: argparse.Namespace) -> int:
    from .scheduler import daily_key

    settings, connection = _settings_and_db(args)
    log_date = args.date or daily_key()
    try:
        record_human_time(
            connection,
            log_date=log_date,
            minutes=args.minutes,
            phase=args.phase,
            note=args.note,
        )
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc
    finally:
        connection.close()
    print(f"사람 처리 시간 기록 완료: {log_date} ({args.phase}) {args.minutes}분")
    return 0


def _cmd_auth_telegram(args: argparse.Namespace) -> int:
    settings = load_settings(args.config)
    secret_store = SecretStore()
    bot_token = args.bot_token
    chat_id = args.chat_id

    if not bot_token:
        try:
            bot_token = input("텔레그램 봇 토큰: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("입력 취소됨", file=sys.stderr)
            return 2
    if not chat_id:
        try:
            chat_id = input("채팅 ID: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("입력 취소됨", file=sys.stderr)
            return 2

    if not bot_token or not chat_id:
        print("봇 토큰과 채팅 ID가 모두 필요해요.", file=sys.stderr)
        return 2

    try:
        secret_store.set("telegram", "bot_token", bot_token)
        secret_store.set("telegram", "chat_id", chat_id)
    except CredentialError as exc:
        print(f"키링 저장 실패: {exc}", file=sys.stderr)
        return 1

    print("텔레그램 봇 토큰과 채팅 ID를 OS 키링에 저장했어요.")
    print("토큰 원문은 저장 중 출력되지 않았어요.")

    if getattr(args, "test", False):
        from .telegram_notify import _build_message_text, _replace_dashboard_link

        dashboard_url = ""
        if settings.raw:
            dashboard_url = settings.raw.get("telegram", {}).get("dashboard_url", "")
        text = _build_message_text(
            "telegram_test",
            "test@example.com",
            "알림 테스트 제목",
            "마스킹 테스트 본문입니다. 개인 정보는 표시되지 않아요.",
            "테스트 알림",
            dashboard_url,
        )
        text = _replace_dashboard_link(text, dashboard_url)
        result = send_telegram(bot_token, chat_id, text, False)
        if "ok" in result:
            print("테스트 알림 발송 완료.")
        else:
            print(f"테스트 알림 발송 실패: {result.get('error')}", file=sys.stderr)
            return 1
    return 0


def _cmd_stats(args: argparse.Namespace) -> int:
    settings, connection = _settings_and_db(args)
    try:
        rows = connection.execute(
            "SELECT category, COUNT(*) AS count FROM messages WHERE status = 'processed' GROUP BY category ORDER BY count DESC"
        ).fetchall()
        print("분류별 저장 건수:")
        for row in rows:
            print(f"  {row['category']}: {row['count']}")
        total = connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0]
        drafts = connection.execute(
            "SELECT COUNT(*) FROM messages WHERE draft_eligible = 1 AND status = 'processed'"
        ).fetchone()[0]
        audit_rows = connection.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
        print(f"전체 저장 행: {total}, 초안 가능: {drafts}, 감사 로그: {audit_rows}")
    finally:
        connection.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")
        sys.stderr.reconfigure(errors="replace")
    except Exception:
        pass

    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "run-once":
            return _cmd_run_once(args)
        if args.command == "daemon":
            return _cmd_daemon(args)
        if args.command == "classify-file":
            return _cmd_classify_file(args)
        if args.command == "draft-file":
            return _cmd_draft_file(args)
        if args.command == "stats":
            return _cmd_stats(args)
        if args.command == "allowlist":
            return _cmd_allowlist(args)
        if args.command == "calibrate":
            return _cmd_calibrate(args)
        if args.command == "doctor":
            return _cmd_doctor(args)
        if args.command == "auth-gmail":
            return _cmd_auth_gmail(args)
        if args.command == "auth-telegram":
            return _cmd_auth_telegram(args)
        if args.command == "shadow-report":
            return _cmd_shadow_report(args)
        if args.command == "log-time":
            return _cmd_log_time(args)
        parser.error(f"unknown command: {args.command}")
        return 2
    except ConfigError as exc:
        print(f"설정 오류: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"실행 실패: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
