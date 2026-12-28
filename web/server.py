from __future__ import annotations

import argparse
import base64
import binascii
import json
import sqlite3
import sys
import threading
import traceback
from dataclasses import asdict
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mailbot.body_crypto import DPAPICrypto
from mailbot.classify import classify
from mailbot.collector import run_once
from mailbot.config import ConfigError, load_settings
from mailbot.draft import create_draft, load_draft_policy
from mailbot.draft_quota import (
    QuotaLimits,
    approve_draft as approve_reservation,
    cancel_draft as cancel_reservation,
    ensure_schema,
    usage_date,
)
from mailbot.model import (
    ACTION_INFO,
    ACTION_NONE,
    ACTION_REPLY,
    ACTION_WORK,
    ClassificationResult,
    MailMessage,
)
from mailbot.normalize import normalize_email_message
from mailbot.secrets import SecretStore
from mailbot.storage import (
    body_status,
    get_body,
    init_db,
    count_telegram_by_account,
    record_run_metric,
    telegram_notifications_for_account,
)
from mailbot.shadow import build_shadow_report
from mailbot.telegram_notify import send_telegram

WEB = Path(__file__).resolve().parent
DIST = WEB / "dist"
TALK = ROOT / "talk"
SAMPLE_ROOT = (ROOT / "sample").resolve()


class App:
    def __init__(
        self,
        settings_path: str,
        policy_path: str,
        body_crypto=None,
    ) -> None:
        self.settings = load_settings(settings_path)
        self.policy_path = policy_path
        self.body_crypto = body_crypto or DPAPICrypto()
        self.db_path = self.settings.paths.get("db") or "data/mailbot.db"
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.db_path, check_same_thread=False)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        init_db(self.connection)
        ensure_schema(self.connection)
        self.connection.row_factory = sqlite3.Row
        self.lock = threading.Lock()
        self.secrets = SecretStore()
        self.collect_lock = threading.Lock()

    def close(self) -> None:
        self.connection.close()

    def account_for(self, message) -> str:
        for account in self.settings.accounts:
            if any(
                recipient.lower() == account.address.lower()
                for recipient in message.recipients
            ):
                return account.id
        raise ConfigError(
            "수신 주소와 일치하는 계정이 없어요. 계정을 직접 선택해 주세요."
        )

    def classify_raw(self, raw: bytes, account_id: str | None):
        probe = normalize_email_message(raw, "probe", "web")
        try:
            account = (
                self.settings.account(account_id)
                if account_id
                else self.settings.account(self.account_for(probe))
            )
        except KeyError as exc:
            raise ConfigError("계정을 찾을 수 없어요.") from exc
        message = normalize_email_message(raw, account.id, "web")
        return account, message, classify(message, account)

    def state(self) -> dict:
        rows = self.connection.execute(
            """
            SELECT * FROM messages
            ORDER BY received_at DESC, processed_at DESC
            LIMIT 200
            """
        ).fetchall()
        reservations = {
            (row["account"], row["message_id"]): row
            for row in self.connection.execute(
                "SELECT * FROM draft_reservations WHERE status != 'cancelled'"
            )
        }
        messages = []
        for row in rows:
            reservation = reservations.get((row["account"], row["message_id"]))
            messages.append(
                {
                    "account": row["account"],
                    "message_id": row["message_id"],
                    "sender": row["sender"],
                    "subject": row["subject"],
                    "received_at": row["received_at"],
                    "category": row["category"],
                    "subtype": row["subtype"],
                    "reason": row["reason"],
                    "confidence": row["confidence"],
                    "high_risk_reasons": json.loads(row["high_risk_reasons"] or "[]"),
                    "draft_eligible": bool(row["draft_eligible"]),
                    "draft_block_reasons": json.loads(
                        row["draft_block_reasons"] or "[]"
                    ),
                    "attachment_flag": row["attachment_flag"],
                    "visibility": row["visibility"],
                    "body_status": body_status(
                        self.connection,
                        row["account"],
                        row["message_id"],
                        crypto=self.body_crypto,
                    ),
                    "status": row["status"],
                    "reservation": (
                        None
                        if reservation is None
                        else {
                            "id": reservation["id"],
                            "status": reservation["status"],
                            "usage_date": reservation["usage_date"],
                        }
                    ),
                }
            )
        active = self.connection.execute(
            "SELECT COUNT(*) FROM draft_reservations WHERE status != 'cancelled' AND usage_date = ?",
            (usage_date(),),
        ).fetchone()[0]
        total = self.connection.execute("SELECT COUNT(*) FROM messages").fetchone()[0]

        # 요약 집계
        category_counts: dict[str, int] = {}
        high_risk_total = 0
        spam_count = 0
        for row in self.connection.execute(
            "SELECT category, high_risk_reasons, visibility, attachment_flag FROM messages WHERE status = 'processed'"
        ).fetchall():
            cat = str(row["category"])
            category_counts[cat] = category_counts.get(cat, 0) + 1
            if cat == "광고성·스팸":
                spam_count += 1
            try:
                risks = json.loads(row["high_risk_reasons"] or "[]")
            except json.JSONDecodeError:
                risks = []
            if risks or bool(row["attachment_flag"]):
                high_risk_total += 1

        notify_count = category_counts.get("확인 필요", 0)
        reply_count = category_counts.get("답장 필요", 0)
        work_count = category_counts.get("작업 필요", 0)
        check_total = notify_count + reply_count + work_count
        spam_rate = round(spam_count / max(total, 1) * 100, 1)

        summary = {
            "category_counts": category_counts,
            "spam_count": spam_count,
            "spam_rate": spam_rate,
            "high_risk_count": high_risk_total,
            "check_needed_total": check_total,
            "reply_count": reply_count,
            "work_count": work_count,
            "notify_count": notify_count,
        }

        # 그림자 보고서
        try:
            shadow = build_shadow_report(self.connection, days=7)
        except Exception:
            shadow = {}

        # 최근 실행
        recent_runs = [
            {
                "started_at": r["started_at"],
                "finished_at": r["finished_at"],
                "duration_ms": r["duration_ms"],
                "processed_count": r["processed_count"],
                "duplicate_count": r["duplicate_count"],
                "failure_count": r["failure_count"],
                "account_status": json.loads(r["account_status"] or "{}"),
            }
            for r in self.connection.execute(
                "SELECT * FROM run_metrics ORDER BY id DESC LIMIT 10"
            ).fetchall()
        ]

        # 계정 헬스
        account_health = {}
        for account in self.settings.accounts:
            rs = self.connection.execute(
                "SELECT last_status, last_success_at FROM run_state WHERE account = ?",
                (account.id,),
            ).fetchone()
            account_health[account.id] = {
                "last_status": rs["last_status"] if rs else "unknown",
                "last_success_at": rs["last_success_at"] if rs else None,
            }

        # 텔레그램
        telegram_info = {"configured": False, "enabled": False, "logs": [], "counts_by_account": {}}
        try:
            bot_token = self.secrets.get("telegram", "bot_token")
            chat_id = self.secrets.get("telegram", "chat_id")
            if bot_token and chat_id:
                telegram_info["configured"] = True
        except Exception:
            pass
        if self.settings.raw:
            telegram_info["enabled"] = bool(
                self.settings.raw.get("telegram", {}).get("enabled", False)
            )
            telegram_info["dashboard_url"] = self.settings.raw.get("telegram", {}).get(
                "dashboard_url", ""
            )
        for account in self.settings.accounts:
            logs = telegram_notifications_for_account(self.connection, account.id, 30)
            telegram_info["logs"].extend(
                {
                    "id": l["id"],
                    "account": l["account"],
                    "message_id": l["message_id"],
                    "event_type": l["event_type"],
                    "tier": l["tier"],
                    "status": l["status"],
                    "preview_masked": l["preview_masked"],
                    "error_type": l["error_type"],
                    "sent_at": l["sent_at"],
                }
                for l in logs
            )
            telegram_info["counts_by_account"][account.id] = count_telegram_by_account(
                self.connection, account.id
            )

        return {
            "db": self.db_path,
            "accounts": [
                {
                    "id": account.id,
                    "address": account.address,
                    "provider": account.provider,
                    "allowed_count": len(account.allowed_senders),
                }
                for account in self.settings.accounts
            ],
            "counts": {"messages": total, "active_reservations": active},
            "messages": messages,
            "summary": summary,
            "shadow": shadow,
            "recent_runs": recent_runs,
            "account_health": account_health,
            "telegram": telegram_info,
        }

    def try_collect(self) -> tuple[int, dict]:
        if not self.collect_lock.acquire(blocking=False):
            return 429, {"error": "수집이 이미 실행 중이에요."}
        try:
            outcome = run_once(
                self.settings,
                self.connection,
                self.secrets,
                body_crypto=self.body_crypto,
            )
            return 200, {
                "ok": True,
                "account_status": outcome.account_status,
                "account_counts": outcome.account_counts,
                "processed": len(outcome.processed),
                "duplicates": outcome.duplicates,
                "failures": outcome.failures,
            }
        finally:
            self.collect_lock.release()

    def samples(self) -> list[dict]:
        result = []
        for directory in ("sample/real", "sample/smoke"):
            for path in sorted((ROOT / directory).glob("*.eml")):
                result.append(
                    {
                        "path": path.relative_to(ROOT).as_posix(),
                        "label": path.name,
                    }
                )
        return result

    def sample_bytes(self, relative_path: str) -> bytes:
        candidate = (ROOT / relative_path).resolve()
        if (
            candidate.suffix != ".eml"
            or SAMPLE_ROOT not in candidate.parents
            or not candidate.is_file()
        ):
            raise ConfigError("sample 폴더의 .eml만 열 수 있어요.")
        return candidate.read_bytes()

    def draft_from_body(
        self,
        account_id: str,
        message_id: str,
        usage_date_value: str | None = None,
    ):
        row = self.connection.execute(
            "SELECT * FROM messages WHERE account = ? AND message_id = ?",
            (account_id, message_id),
        ).fetchone()
        if row is None:
            raise ConfigError("메일을 찾을 수 없어요.")
        status = body_status(
            self.connection, account_id, message_id, crypto=self.body_crypto
        )
        if status != "ready":
            raise ConfigError(
                "임시 본문이 없거나 만료됐어요. 원본 .eml을 올려 확인해 주세요."
            )
        plaintext = get_body(
            self.connection, account_id, message_id, crypto=self.body_crypto
        )
        if plaintext is None:
            raise ConfigError(
                "임시 본문이 없거나 만료됐어요. 원본 .eml을 올려 확인해 주세요."
            )
        account = self.settings.account(account_id)
        block_reasons = json.loads(row["draft_block_reasons"] or "[]")
        high_risk = json.loads(row["high_risk_reasons"] or "[]")
        attachment_required = bool(row["attachment_flag"]) or (
            "첨부 내용 확인 필요" in block_reasons
        )
        try:
            received_at = datetime.fromisoformat(row["received_at"])
        except ValueError:
            received_at = None
        category = row["category"]
        action = {
            "작업 필요": ACTION_WORK,
            "답장 필요": ACTION_REPLY,
            "확인 필요": ACTION_INFO,
        }.get(category, ACTION_NONE)
        message = MailMessage(
            message_id=message_id,
            account=account_id,
            account_type=account.provider,
            sender=row["sender"],
            subject=row["subject"],
            body_text=plaintext,
            attachments=(),
            recipients=(),
            received_at=received_at,
        )
        result = ClassificationResult(
            message_id=message_id,
            account=account_id,
            sender=row["sender"],
            subject=row["subject"],
            category=category,
            reason=row["reason"],
            confidence=float(row["confidence"]),
            subtype=row["subtype"],
            action=action,
            high_risk_reasons=tuple(high_risk),
            draft_eligible=bool(row["draft_eligible"]),
            draft_block_reasons=tuple(block_reasons),
            attachment_required=attachment_required,
            attachment_flag=row["attachment_flag"],
            visibility=row["visibility"],
            ambiguity=row["subtype"] == "애매한 확인 필요",
        )
        policy = load_draft_policy(self.policy_path)
        limits = QuotaLimits(
            per_account=int(self.settings.limits["drafts_per_account_per_day"]),
            total=int(self.settings.limits["drafts_total_per_day"]),
        )
        with self.lock:
            outcome = create_draft(
                self.connection,
                account,
                message,
                result,
                policy,
                limits=limits,
                usage_date_value=usage_date_value,
            )
        return account, result, outcome, usage_date_value or usage_date()


class ConcurrencyLimiter:
    def __init__(self, limit: int) -> None:
        self._semaphore = threading.Semaphore(max(1, limit))

    def acquire(self, timeout: float = 0) -> bool:
        return self._semaphore.acquire(timeout=timeout)

    def release(self) -> None:
        self._semaphore.release()


class Handler(BaseHTTPRequestHandler):
    server: "Server"

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} {self.command} {urlparse(self.path).path}")

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, status: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: Path, content_type: str, csp: str | None = None) -> None:
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        if csp is None:
            if content_type.startswith("text/html"):
                csp = (
                    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data:; font-src 'self' data:; object-src 'none'; base-uri 'none'"
                )
        if csp:
            self.send_header("Content-Security-Policy", csp)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _decode_base64(self, value: str) -> bytes:
        try:
            raw = base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ConfigError("본문 인코딩이 올바르지 않아요.") from exc
        if not raw:
            raise ConfigError("본문이 비어 있어요.")
        return raw

    def _read_json(self) -> dict:
        content_type = self.headers.get("Content-Type", "")
        if not content_type.startswith("application/json"):
            raise ConfigError("Content-Type은 application/json이어야 해요.")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ConfigError("요청 본문 길이가 올바르지 않아요.") from exc
        if length <= 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise ConfigError("요청이 너무 커요.")
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc != self.headers.get("Host", ""):
            raise ConfigError("허용되지 않은 출처예요.")
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ConfigError("요청 본문이 올바른 JSON이 아니에요.") from exc
        if not isinstance(payload, dict):
            raise ConfigError("요청 본문은 객체여야 해요.")
        return payload

    def _check_source(self) -> None:
        host = self.headers.get("Host", "")
        port = self.server.server_address[1]
        allowed = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        if host not in allowed:
            raise ConfigError("허용되지 않은 호스트예요.")
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc not in allowed:
            raise ConfigError("허용되지 않은 출처예요.")

    def do_GET(self) -> None:
        if not self.server.concurrency.acquire():
            self._send_json(429, {"error": "동시 요청 상한에 도달했어요. 잠시 후 다시 시도해요."})
            return
        try:
            self._handle_get()
        finally:
            self.server.concurrency.release()

    def _handle_get(self) -> None:
        path = urlparse(self.path).path
        try:
            self._check_source()
            # SPA 라우팅: /로 시작하면 dist 먼저, 없으면 폴백
            if path == "/" or path.startswith("/app") or path.startswith("/style") or path.startswith("/assets"):
                # /assets/* 경로는 dist/assets에서 서빙 (경로 탈출 방지)
                if path.startswith("/assets/"):
                    safe_name = path[len("/assets/"):]
                    if not safe_name or "/" in safe_name or safe_name.startswith("."):
                        self._send_json(404, {"error": "없는 경로예요."})
                        return
                    asset_path = DIST / "assets" / safe_name
                    if asset_path.is_file():
                        content_type = _guess_content_type(safe_name)
                        self._send_file(asset_path, content_type)
                        return
                    self._send_json(404, {"error": "없는 경로예요."})
                    return
                # index.html / app.js / style.css: dist 우선, 없으면 기존 폴백
                if path == "/":
                    fname = "index.html"
                elif path == "/app.js" or path.startswith("/app."):
                    fname = path[1:]
                elif path == "/style.css" or path.startswith("/style."):
                    fname = path[1:]
                else:
                    self._send_json(404, {"error": "없는 경로예요."})
                    return
                dist_file = DIST / fname
                if dist_file.is_file():
                    self._serve_spa_file(dist_file, fname)
                    return
                web_file = WEB / fname
                if web_file.is_file():
                    content_type = _guess_content_type(fname)
                    self._send_file(web_file, content_type)
                    return
                self._send_json(404, {"error": "없는 경로예요."})
                return
            elif path == "/api/state":
                with self.server.app.lock:
                    payload = self.server.app.state()
                self._send_json(200, payload)
            elif path == "/api/samples":
                self._send_json(200, {"samples": self.server.app.samples()})
            elif path == "/api/sample":
                query = parse_qs(urlparse(self.path).query)
                values = {key: items[0] for key, items in query.items()}
                raw = self.server.app.sample_bytes(values.get("path", ""))
                self._send_json(
                    200, {"raw_base64": base64.b64encode(raw).decode("ascii")}
                )
            elif path == "/talk/intro.html":
                self._send_file(TALK / "intro.html", "text/html; charset=utf-8", csp="")
                return
            elif path == "/talk/roadmap.html":
                self._send_file(TALK / "roadmap.html", "text/html; charset=utf-8", csp="")
                return
            elif path == "/api/demo/result":
                from demo_send import read_demo_result

                self._send_json(200, read_demo_result())
                return
            else:
                self._send_json(404, {"error": "없는 경로예요."})
        except ConfigError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception:
            traceback.print_exc()
            self._send_json(500, {"error": "요청을 처리하지 못했어요."})

    def _serve_spa_file(self, path: Path, fname: str) -> None:
        content_type = _guess_content_type(fname)
        csp = None
        if fname == "index.html":
            csp = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; font-src 'self' data:; object-src 'none'; base-uri 'none'"
            )
        self._send_file(path, content_type, csp=csp)

    def _send_index_html(self) -> None:
        """SPA 진입점 HTML 서빙 (dist 우선, 폴백 기존)."""
        if (DIST / "index.html").is_file():
            self._serve_spa_file(DIST / "index.html", "index.html")
        elif (WEB / "index.html").is_file():
            self._send_file(WEB / "index.html", "text/html; charset=utf-8")
        else:
            self._send_json(404, {"error": "없는 경로예요."})

    def do_POST(self) -> None:
        if not self.server.concurrency.acquire():
            self._send_json(429, {"error": "동시 요청 상한에 도달했어요. 잠시 후 다시 시도해요."})
            return
        try:
            self._handle_post()
        finally:
            self.server.concurrency.release()

    def _handle_post(self) -> None:
        path = urlparse(self.path).path
        try:
            self._check_source()
            if path == "/demo/send":
                from demo_send import render_demo_html, run_demo_send

                try:
                    bot_token = self.server.app.secrets.get("telegram", "bot_token")
                    chat_id = self.server.app.secrets.get("telegram", "chat_id")
                except Exception:
                    bot_token = ""
                    chat_id = ""
                dashboard_url = ""
                if self.server.app.settings.raw:
                    dashboard_url = self.server.app.settings.raw.get("telegram", {}).get(
                        "dashboard_url", ""
                    )
                self._send_html(200, render_demo_html(run_demo_send(bot_token, chat_id, dashboard_url)))
                return
            payload = self._read_json()
            if path == "/api/classify":
                raw = self._decode_base64(payload.get("raw_base64", ""))
                account_id = payload.get("account") or None
                account, _message, result = self.server.app.classify_raw(
                    raw, account_id
                )
                self._send_json(
                    200, {"account": account.id, "result": asdict(result)}
                )
                return
            if path == "/api/draft":
                raw = self._decode_base64(payload.get("raw_base64", ""))
                account_id = payload.get("account") or None
                account, _message, result = self.server.app.classify_raw(
                    raw, account_id
                )
                policy = load_draft_policy(self.server.app.policy_path)
                limits = QuotaLimits(
                    per_account=int(
                        self.server.app.settings.limits["drafts_per_account_per_day"]
                    ),
                    total=int(self.server.app.settings.limits["drafts_total_per_day"]),
                )
                with self.server.app.lock:
                    outcome = create_draft(
                        self.server.app.connection,
                        account,
                        _message,
                        result,
                        policy,
                        limits=limits,
                    )
                draft = outcome.draft
                self._send_json(
                    200,
                    {
                        "account": account.id,
                        "usage_date": usage_date(),
                        "result": asdict(result),
                        "allowed": outcome.allowed,
                        "reasons": list(outcome.reasons),
                        "draft": (
                            None
                            if draft is None
                            else {
                                "status": draft.status,
                                "text": draft.text,
                                "evidence": list(draft.evidence),
                                "checks": [
                                    {
                                        "name": check.name,
                                        "passed": check.passed,
                                        "reason": check.reason,
                                    }
                                    for check in draft.checks
                                ],
                                "reservation_id": draft.reservation_id,
                                "template_name": draft.template_name,
                            }
                        ),
                    },
                )
                return
            if path == "/api/collect":
                status, payload = self.server.app.try_collect()
                self._send_json(status, payload)
                return
            if path == "/api/draft-from-body":
                account_id = payload.get("account", "")
                message_id = payload.get("message_id", "")
                usage_date_value = payload.get("usage_date") or None
                try:
                    account, result, outcome, used_date = (
                        self.server.app.draft_from_body(
                            account_id, message_id, usage_date_value
                        )
                    )
                except ConfigError as exc:
                    status = 409 if "임시 본문" in str(exc) else 400
                    self._send_json(status, {"error": str(exc)})
                    return
                draft = outcome.draft
                self._send_json(
                    200,
                    {
                        "account": account.id,
                        "usage_date": used_date,
                        "result": asdict(result),
                        "allowed": outcome.allowed,
                        "reasons": list(outcome.reasons),
                        "draft": (
                            None
                            if draft is None
                            else {
                                "status": draft.status,
                                "text": draft.text,
                                "evidence": list(draft.evidence),
                                "checks": [
                                    {
                                        "name": check.name,
                                        "passed": check.passed,
                                        "reason": check.reason,
                                    }
                                    for check in draft.checks
                                ],
                                "reservation_id": draft.reservation_id,
                                "template_name": draft.template_name,
                            }
                        ),
                    },
                )
                return
            if path == "/api/demo/send":
                from demo_send import run_demo_send

                try:
                    bot_token = self.server.app.secrets.get("telegram", "bot_token")
                    chat_id = self.server.app.secrets.get("telegram", "chat_id")
                except Exception:
                    bot_token = ""
                    chat_id = ""
                dashboard_url = ""
                if self.server.app.settings.raw:
                    dashboard_url = self.server.app.settings.raw.get("telegram", {}).get(
                        "dashboard_url", ""
                    )
                self._send_json(200, run_demo_send(bot_token, chat_id, dashboard_url))
                return
            if path == "/api/telegram/test":
                try:
                    bot_token = self.server.app.secrets.get("telegram", "bot_token")
                    chat_id = self.server.app.secrets.get("telegram", "chat_id")
                except Exception:
                    self._send_json(
                        400,
                        {
                            "error": "텔레그램 토큰이 키링에 등록되지 않았어요.",
                            "setup": "python -B -m mailbot auth-telegram --bot-token <TOKEN> --chat-id <CHAT_ID> [--test]",
                        },
                    )
                    return
                if not bot_token or not chat_id:
                    self._send_json(
                        400,
                        {
                            "error": "텔레그램 토큰을 키링에 등록해 주세요.",
                            "setup": "python -B -m mailbot auth-telegram --bot-token <TOKEN> --chat-id <CHAT_ID> [--test]",
                        },
                    )
                    return
                from .telegram_notify import _build_message_text, _replace_dashboard_link

                dashboard_url = ""
                if self.server.app.settings.raw:
                    dashboard_url = self.server.app.settings.raw.get("telegram", {}).get(
                        "dashboard_url", ""
                    )
                text = _build_message_text(
                    "test",
                    "test@example.com",
                    "텔레그램 알림 테스트",
                    "이 메시지는 테스트 알림이에요. 마스킹이 정상 적용되었어요.",
                    "테스트 알림",
                    dashboard_url,
                )
                text = _replace_dashboard_link(text, dashboard_url)
                result = send_telegram(bot_token, chat_id, text, False)
                if "ok" in result:
                    self._send_json(200, {"ok": True, "message": "테스트 알림 발송 완료"})
                else:
                    self._send_json(200, {"ok": False, "error": result.get("error")})
                return
            if path in ("/api/approve", "/api/cancel"):
                account_id = payload.get("account", "")
                message_id = payload.get("message_id", "")
                date_value = payload.get("usage_date", "")
                with self.server.app.lock:
                    ok = (
                        approve_reservation(
                            self.server.app.connection,
                            account_id,
                            message_id,
                            date_value,
                        )
                        if path == "/api/approve"
                        else cancel_reservation(
                            self.server.app.connection,
                            account_id,
                            message_id,
                            date_value,
                        )
                    )
                    row = self.server.app.connection.execute(
                        """
                        SELECT status FROM draft_reservations
                        WHERE account = ? AND message_id = ? AND usage_date = ?
                        """,
                        (account_id, message_id, date_value),
                    ).fetchone()
                self._send_json(
                    200,
                    {
                        "ok": bool(ok),
                        "status": None if row is None else row["status"],
                    },
                )
                return
            self._send_json(404, {"error": "없는 경로예요."})
        except ConfigError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception:
            traceback.print_exc()
            self._send_json(500, {"error": "요청을 처리하지 못했어요."})


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        address: tuple[str, int],
        app: App,
        max_concurrency: int = 8,
    ) -> None:
        self.app = app
        self.concurrency = ConcurrencyLimiter(max_concurrency)
        super().__init__(address, Handler)


def main() -> int:
    parser = argparse.ArgumentParser(description="메일 확인 화면(로컬 전용, 자동 발송 없음)")
    parser.add_argument("--config", default="config/settings.json")
    parser.add_argument("--policy", default="config/draft_policy.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--max-concurrency", type=int, default=8)
    args = parser.parse_args()

    app = App(args.config, args.policy)
    server = Server((args.host, args.port), app, max_concurrency=args.max_concurrency)
    print(f"메일 확인 화면: http://{args.host}:{args.port}")
    print("자동 발송은 없어요. Ctrl+C로 종료해요.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        app.close()
    return 0


def _guess_content_type(fname: str) -> str:
    ext = Path(fname).suffix.lower()
    return {
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".png": "image/png",
        ".svg": "image/svg+xml",
        ".woff2": "font/woff2",
        ".woff": "font/woff",
        ".ttf": "font/ttf",
    }.get(ext, "application/octet-stream")


if __name__ == "__main__":
    raise SystemExit(main())