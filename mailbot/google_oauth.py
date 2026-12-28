from __future__ import annotations

import base64
import hashlib
import html
import json
import secrets as py_secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable

from .secrets import CredentialError, SecretStore

GMAIL_READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
OAUTH_CLIENT_SERVICE = "google_oauth"


class OAuthError(RuntimeError):
    pass


class OAuthExpiredError(OAuthError):
    """Refresh token expired, revoked, or OAuth client rejected."""


class OAuthTransientError(OAuthError):
    """Temporary network or 5xx error while contacting Google OAuth endpoints."""


def _utc_now(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(timezone.utc)


def _pkce_pair() -> tuple[str, str]:
    verifier = py_secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def mask_client_id(client_id: str) -> str:
    if len(client_id) <= 12:
        return "***"
    return f"{client_id[:8]}...{client_id[-8:]}"


def import_client_json(path: str | Path, secret_store: SecretStore) -> str:
    raw = Path(path).read_text(encoding="utf-8")
    data = json.loads(raw)
    section = data.get("installed") or data.get("web") or data
    if not isinstance(section, dict):
        raise OAuthError("OAuth 클라이언트 JSON 형식이 올바르지 않아요.")
    client_id = str(section.get("client_id") or "").strip()
    client_secret = str(section.get("client_secret") or "").strip()
    if not client_id or not client_secret:
        raise OAuthError("OAuth 클라이언트 JSON에 client_id 또는 client_secret이 없어요.")
    secret_store.set(OAUTH_CLIENT_SERVICE, "client_id", client_id)
    secret_store.set(OAUTH_CLIENT_SERVICE, "client_secret", client_secret)
    return mask_client_id(client_id)


def load_oauth_client(secret_store: SecretStore) -> tuple[str, str]:
    client_id = secret_store.get(OAUTH_CLIENT_SERVICE, "client_id")
    client_secret = secret_store.get(OAUTH_CLIENT_SERVICE, "client_secret")
    return client_id, client_secret


def has_refresh_credentials(account_id: str, secret_store: SecretStore) -> bool:
    try:
        secret_store.get(account_id, "gmail_refresh_token")
        load_oauth_client(secret_store)
        return True
    except CredentialError:
        return False


def token_is_expiring(
    expires_at: str | None,
    skew_seconds: int = 120,
    now: datetime | None = None,
) -> bool:
    if not expires_at:
        return False
    try:
        parsed = datetime.fromisoformat(expires_at)
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc) <= _utc_now(now) + timedelta(seconds=skew_seconds)


def _post_token(
    params: dict[str, str],
    opener: Callable | None = None,
) -> dict:
    actual_opener = opener or urllib.request.urlopen
    body = urllib.parse.urlencode(params).encode("utf-8")
    request = urllib.request.Request(
        GOOGLE_TOKEN_URL,
        data=body,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with actual_opener(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw_detail = exc.read().decode("utf-8", "replace")[:400]
        error_code = ""
        try:
            parsed = json.loads(raw_detail)
            error_code = str(parsed.get("error") or "")
        except Exception:
            pass
        if exc.code in (400, 401, 403):
            raise OAuthExpiredError(
                f"Gmail 토큰 갱신에 실패했어요({error_code or exc.code}). "
                "리프레시 토큰이 만료(테스트 모드 7일)되었거나 철회되었을 수 있어요. "
                "다시 인증해 주세요."
            ) from exc
        if 500 <= exc.code < 600 or exc.code == 429:
            raise OAuthTransientError(
                f"Google OAuth 서버 일시 오류({exc.code})"
            ) from exc
        raise OAuthError(f"Google OAuth 토큰 요청 실패({exc.code})") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OAuthTransientError(f"Google OAuth 네트워크 오류: {type(exc).__name__}") from exc


def store_tokens(
    account_id: str,
    token_payload: dict,
    secret_store: SecretStore,
    now: datetime | None = None,
) -> dict[str, str]:
    access_token = str(token_payload.get("access_token") or "").strip()
    if not access_token:
        raise OAuthError("Google 응답에 access_token이 없어요.")
    secret_store.set(account_id, "gmail_access_token", access_token)

    refresh_token = str(token_payload.get("refresh_token") or "").strip()
    if refresh_token:
        secret_store.set(account_id, "gmail_refresh_token", refresh_token)

    expires_in = int(token_payload.get("expires_in") or 3600)
    expires_at = (_utc_now(now) + timedelta(seconds=expires_in)).isoformat(timespec="seconds")
    secret_store.set(account_id, "gmail_token_expires_at", expires_at)
    return {
        "expires_at": expires_at,
        "has_refresh_token": "yes" if refresh_token else "no",
    }


def refresh_access_token(
    account_id: str,
    secret_store: SecretStore,
    opener: Callable | None = None,
    now: datetime | None = None,
) -> str:
    try:
        refresh_token = secret_store.get(account_id, "gmail_refresh_token")
        client_id, client_secret = load_oauth_client(secret_store)
    except CredentialError as exc:
        raise OAuthExpiredError(
            f"계정 '{account_id}'의 Gmail 리프레시 토큰 또는 OAuth 클라이언트 정보가 없어요. "
            f"'python -m mailbot auth-gmail --account {account_id}'로 인증해 주세요."
        ) from exc

    payload = _post_token(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        opener=opener,
    )
    store_tokens(account_id, payload, secret_store, now=now)
    return str(payload["access_token"]).strip()


def build_auth_url(
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    login_hint: str = "",
    scope: str = GMAIL_READONLY_SCOPE,
) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": scope,
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    }
    if login_hint:
        params["login_hint"] = login_hint
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def exchange_auth_code(
    client_id: str,
    client_secret: str,
    code: str,
    redirect_uri: str,
    code_verifier: str,
    opener: Callable | None = None,
) -> dict:
    return _post_token(
        {
            "client_id": client_id,
            "client_secret": client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
            "grant_type": "authorization_code",
        },
        opener=opener,
    )


def run_local_oauth_flow(
    account_id: str,
    account_address: str,
    secret_store: SecretStore,
    open_browser: bool = True,
    timeout_seconds: int = 300,
    port: int = 0,
    url_sink: Callable[[str], None] | None = None,
    scope: str = GMAIL_READONLY_SCOPE,
) -> dict[str, str]:
    client_id, client_secret = load_oauth_client(secret_store)
    verifier, challenge = _pkce_pair()
    expected_state = py_secrets.token_urlsafe(24)
    done = threading.Event()
    result_box: dict[str, str] = {}

    class CallbackHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            pass

        def _respond(self, status: int, title: str, message: str) -> None:
            body = (
                "<!doctype html><html lang='ko'><head><meta charset='utf-8'>"
                f"<title>{html.escape(title)}</title></head>"
                "<body style='font-family:sans-serif;padding:32px;line-height:1.6'>"
                f"<h2>{html.escape(title)}</h2><p>{html.escape(message)}</p>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/callback":
                self._respond(404, "찾을 수 없음", "잘못된 경로예요.")
                return
            query = urllib.parse.parse_qs(parsed.query)
            error = (query.get("error") or [""])[0]
            state = (query.get("state") or [""])[0]
            code = (query.get("code") or [""])[0]
            if error:
                result_box["error"] = f"Google 인증 거부 또는 오류: {error}"
                self._respond(400, "인증 취소", "인증을 완료하지 않았어요. 이 탭을 닫아 주세요.")
                done.set()
                return
            if state != expected_state or not code:
                result_box["error"] = "OAuth state 검증에 실패했거나 코드가 없어요."
                self._respond(400, "인증 실패", "요청 검증에 실패했어요. 다시 시도해 주세요.")
                done.set()
                return
            result_box["code"] = code
            self._respond(
                200,
                "Gmail 읽기 전용 인증 완료",
                f"{account_address} 계정의 읽기 전용 토큰을 안전하게 저장하는 중이에요. 이 탭을 닫아도 됩니다.",
            )
            done.set()

    server = HTTPServer(("127.0.0.1", port), CallbackHandler)
    actual_port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{actual_port}/callback"
    auth_url = build_auth_url(
        client_id=client_id,
        redirect_uri=redirect_uri,
        state=expected_state,
        code_challenge=challenge,
        login_hint=account_address,
        scope=scope,
    )

    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        if url_sink is not None:
            url_sink(auth_url)
        else:
            print(f"AUTH_URL={auth_url}", flush=True)
        if open_browser:
            webbrowser.open(auth_url)
        if not done.wait(timeout=timeout_seconds):
            raise OAuthError("시간 초과: 브라우저에서 OAuth 동의를 완료하지 않았어요.")
    finally:
        server.shutdown()
        server.server_close()

    if "error" in result_box:
        raise OAuthError(result_box["error"])

    payload = exchange_auth_code(
        client_id=client_id,
        client_secret=client_secret,
        code=result_box["code"],
        redirect_uri=redirect_uri,
        code_verifier=verifier,
    )
    meta = store_tokens(account_id, payload, secret_store)
    return meta
