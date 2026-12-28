from __future__ import annotations

import base64
import imaplib
import json
import time
import urllib.error
import urllib.request
from email import message_from_bytes, policy
from datetime import datetime
from typing import Optional

from .config import AccountSettings
from .google_oauth import (
    OAuthExpiredError,
    OAuthTransientError,
    has_refresh_credentials,
    refresh_access_token,
    token_is_expiring,
)
from .model import MailMessage
from .normalize import normalize_email_message, normalize_gmail_message
from .secrets import CredentialError, SecretStore


def _parse_failed_message_id(account_id: str, provider_id: str) -> str:
    """해석에 실패한 메일의 식별값. provider_id 기반으로 생성해 다음 회차 중복을 막아요."""
    return f"<{account_id}:{provider_id}:parse_failed>"


def _record_parse_failure(
    account_id: str,
    provider_id: str,
    exception_type: str,
    exception_detail: str,
) -> None:
    """해석 실패 1건을 감사 로그에 기록해요. DB 연결은 호출 측(collector)에서 넘겨받아요."""
    pass


class GatewayError(RuntimeError):
    pass


class AuthError(GatewayError):
    pass


class RateLimitError(GatewayError):
    pass


class TransientError(GatewayError):
    pass


class PermanentError(GatewayError):
    pass


class MailGateway:
    account_id: str

    def fetch_new(self, limit: int, since: Optional[datetime] = None) -> list[MailMessage]:
        raise NotImplementedError


class GmailGateway(MailGateway):
    account_id = "gmail"

    def __init__(self, account: AccountSettings, secrets: SecretStore) -> None:
        self.account = account
        self.secrets = secrets
        self.base_url = "https://gmail.googleapis.com/gmail/v1/users/me"
        self._seen_provider_ids: set[str] | None = None
        self.last_skipped_count: int = 0

    def set_seen_provider_ids(self, seen_ids: set[str]) -> None:
        self._seen_provider_ids = seen_ids

    def fetch_new(
        self,
        limit: int,
        since: Optional[datetime] = None,
        skip_provider_ids: set[str] | None = None,
        on_skipped=None,
    ) -> list[MailMessage]:
        url = f"{self.base_url}/messages?q=is:unread&maxResults={limit}"
        data = self._get(url)
        messages: list[MailMessage] = []
        skip_set = skip_provider_ids or self._seen_provider_ids or set()
        for reference in data.get("messages", [])[:limit]:
            provider_id = reference.get("id", "")
            if not provider_id:
                continue
            if provider_id in skip_set:
                if on_skipped is not None:
                    on_skipped(provider_id)
                self.last_skipped_count += 1
                continue
            message = self._get(f"{self.base_url}/messages/{provider_id}?format=full")
            messages.append(normalize_gmail_message(message, self.account.id))
        return messages

    def _refresh_token(self) -> str:
        try:
            return refresh_access_token(self.account.id, self.secrets)
        except OAuthExpiredError as exc:
            raise AuthError(str(exc)) from exc
        except OAuthTransientError as exc:
            raise TransientError(str(exc)) from exc

    def _access_token(self) -> tuple[str, bool]:
        """Return (access_token, was_refreshed)."""
        expires_at = None
        try:
            expires_at = self.secrets.get(self.account.id, "gmail_token_expires_at")
        except CredentialError:
            expires_at = None

        if expires_at and token_is_expiring(expires_at) and has_refresh_credentials(self.account.id, self.secrets):
            return self._refresh_token(), True

        try:
            return self.secrets.get(self.account.id, "gmail_access_token"), False
        except CredentialError as exc:
            if has_refresh_credentials(self.account.id, self.secrets):
                return self._refresh_token(), True
            raise AuthError(f"Gmail credential missing: {exc}") from exc

    def _get(self, url: str, attempts: int = 2) -> dict:
        last_error: Exception | None = None
        refreshed = False
        attempt = 0
        while attempt < attempts:
            try:
                token, did_refresh = self._access_token()
                if did_refresh:
                    refreshed = True
                request = urllib.request.Request(
                    url,
                    headers={
                        "Authorization": f"Bearer {token}",
                        "Accept": "application/json",
                    },
                )
                with urllib.request.urlopen(request, timeout=30) as response:
                    return json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:800]
                if exc.code == 401:
                    if not refreshed and has_refresh_credentials(self.account.id, self.secrets):
                        self._refresh_token()
                        refreshed = True
                        continue
                    raise AuthError(
                        f"Gmail 인증에 실패했어요(토큰 만료·재인증 필요): {detail}"
                    ) from exc
                if exc.code == 429 or (exc.code == 403 and "rate" in detail.lower()):
                    last_error = RateLimitError(f"Gmail rate limit: {detail}")
                    if attempt + 1 < attempts:
                        time.sleep(2 * (attempt + 1))
                        attempt += 1
                        continue
                    raise last_error from exc
                if 500 <= exc.code < 600:
                    last_error = TransientError(f"Gmail server error {exc.code}: {detail}")
                    if attempt + 1 < attempts:
                        time.sleep(2 * (attempt + 1))
                        attempt += 1
                        continue
                    raise last_error from exc
                raise PermanentError(f"Gmail request failed ({exc.code}): {detail}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = TransientError(f"Gmail network error: {exc}")
                if attempt + 1 < attempts:
                    time.sleep(2 * (attempt + 1))
                    attempt += 1
                    continue
                raise last_error from exc
            except CredentialError as exc:
                raise AuthError(f"Gmail credential missing: {exc}") from exc
            attempt += 1
        raise last_error or TransientError("Gmail request failed")

    def send(self, raw: bytes) -> dict:
        token, _ = self._access_token()
        payload = {"raw": base64.urlsafe_b64encode(raw).decode().rstrip("=")}
        request = urllib.request.Request(
            f"{self.base_url}/messages/send",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))

    def fetch_new(
        self,
        limit: int,
        since: Optional[datetime] = None,
        skip_provider_ids: set[str] | None = None,
        on_skipped=None,
    ) -> list[MailMessage]:
        url = f"{self.base_url}/messages?q=is:unread&maxResults={limit}"
        data = self._get(url)
        messages: list[MailMessage] = []
        skip_set = skip_provider_ids or self._seen_provider_ids or set()
        for reference in data.get("messages", [])[:limit]:
            provider_id = reference.get("id", "")
            if not provider_id:
                continue
            if provider_id in skip_set:
                if on_skipped is not None:
                    on_skipped(provider_id)
                self.last_skipped_count += 1
                continue
            try:
                message = self._get(f"{self.base_url}/messages/{provider_id}?format=full")
                normalized = normalize_gmail_message(message, self.account.id)
            except Exception as exc:
                normalized = None
                _record_parse_failure(
                    self.account.id,
                    provider_id,
                    type(exc).__name__,
                    str(exc),
                )
            if normalized is not None:
                messages.append(normalized)
            else:
                messages.append(
                    MailMessage(
                        message_id=_parse_failed_message_id(self.account.id, provider_id),
                        account=self.account.id,
                        account_type="gmail",
                        sender="",
                        subject="",
                        body_text="",
                        parse_failed=True,
                    )
                )
        return messages


class NaverGateway(MailGateway):
    account_id = "naver"

    def __init__(self, account: AccountSettings, secrets: SecretStore) -> None:
        self.account = account
        self.secrets = secrets
        self._seen_provider_ids: set[str] | None = None
        self.last_skipped_count: int = 0

    def set_seen_provider_ids(self, seen_ids: set[str]) -> None:
        self._seen_provider_ids = seen_ids

    def fetch_new(
        self,
        limit: int,
        since: Optional[datetime] = None,
        skip_provider_ids: set[str] | None = None,
        on_skipped=None,
    ) -> list[MailMessage]:
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                return self._fetch_once(limit, skip_provider_ids, on_skipped)
            except (RateLimitError, TransientError) as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(2)
                    continue
                raise last_error from exc
        raise last_error or TransientError("Naver fetch failed")

    def _fetch_once(
        self,
        limit: int,
        skip_provider_ids: set[str] | None = None,
        on_skipped=None,
    ) -> list[MailMessage]:
        imap = None
        skip_set = skip_provider_ids or self._seen_provider_ids or set()
        try:
            try:
                imap = imaplib.IMAP4_SSL("imap.naver.com", 993, timeout=30)
            except (OSError, imaplib.IMAP4.error) as exc:
                raise TransientError(f"Naver connection failed: {exc}") from exc

            try:
                password = self.secrets.get(self.account.id, "naver_app_password")
            except CredentialError as exc:
                raise AuthError(f"Naver credential missing: {exc}") from exc

            try:
                imap.login(self.account.address, password)
            except imaplib.IMAP4.error as exc:
                text = str(exc)
                if "AUTH" in text.upper() or "LOGIN" in text.upper():
                    raise AuthError(
                        f"네이버 IMAP 인증 실패(앱 비밀번호 만료 또는 90일 미사용 IMAP 해제 확인 필요): {text}"
                    ) from exc
                raise TransientError(f"Naver login failed: {text}") from exc

            try:
                status, data = imap.select("INBOX", readonly=True)
            except imaplib.IMAP4.error as exc:
                raise TransientError(f"Naver mailbox selection failed: {exc}") from exc
            if status != "OK":
                raise TransientError(f"Naver mailbox selection failed: {data!r}")

            try:
                status, data = imap.uid("search", None, "UNSEEN")
            except imaplib.IMAP4.error as exc:
                raise TransientError(f"Naver UID search failed: {exc}") from exc
            if status != "OK":
                raise TransientError(f"Naver UID search failed: {data!r}")
            uids = [uid for uid in (data[0] or b"").split() if uid]
            if not uids:
                return []
            if len(uids) > limit:
                uids = uids[-limit:]

            messages: list[MailMessage] = []
            for uid in uids:
                uid_str = uid.decode()
                if uid_str in skip_set:
                    if on_skipped is not None:
                        on_skipped(uid_str)
                    self.last_skipped_count += 1
                    continue
                status, data = imap.uid("fetch", uid, "(BODY.PEEK[])")
                if status != "OK" or not data or data[0] is None:
                    raise TransientError(f"Naver fetch failed for UID {uid!r}")
                payload = data[0]
                raw = payload[1] if isinstance(payload, tuple) else payload
                if not raw:
                    raise TransientError(f"Naver fetch returned an empty message for UID {uid!r}")
                try:
                    normalized = normalize_email_message(
                        raw,
                        self.account.id,
                        "naver",
                        message_id_override=None,
                    )
                except Exception as exc:
                    normalized = None
                    _record_parse_failure(
                        self.account.id,
                        uid_str,
                        type(exc).__name__,
                        str(exc),
                    )
                if normalized is not None:
                    messages.append(normalized)
                else:
                    messages.append(
                        MailMessage(
                            message_id=_parse_failed_message_id(self.account.id, uid_str),
                            account=self.account.id,
                            account_type="naver",
                            sender="",
                            subject="",
                            body_text="",
                            parse_failed=True,
                        )
                    )
            return messages
        finally:
            if imap is not None:
                try:
                    imap.logout()
                except Exception:
                    pass

    def fetch_new(
        self,
        limit: int,
        since: Optional[datetime] = None,
        skip_provider_ids: set[str] | None = None,
        on_skipped=None,
    ) -> list[MailMessage]:
        last_error: Exception | None = None
        for attempt in range(2):
            try:
                return self._fetch_once(limit, skip_provider_ids, on_skipped)
            except (RateLimitError, TransientError) as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(2)
                    continue
                raise last_error from exc
        raise last_error or TransientError("Naver fetch failed")


def build_gateway(account: AccountSettings, secrets: SecretStore) -> MailGateway:
    if account.provider == "gmail":
        return GmailGateway(account, secrets)
    if account.provider == "naver":
        return NaverGateway(account, secrets)
    raise PermanentError(f"unsupported provider: {account.provider}")
