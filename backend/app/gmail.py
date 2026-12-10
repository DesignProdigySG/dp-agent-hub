"""The hub's own Gmail mailbox (e.g. agents@), through Google's REST API.

The mailbox is a member of each channel's Google Group, so everything sent to a channel lands
here. The hub reads it, labels what it has handled and saves reply drafts. It never sends:
there is deliberately no send call in this module (a test checks), so a person always presses
Send in Gmail.

Sign-in is OAuth for an Internal Google app (Settings > Email channels): the refresh token is
stored encrypted like any other secret; access tokens live in memory only.
"""

import base64
import hashlib
import html
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import getaddresses, parseaddr
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import get_settings

SCOPE = "https://www.googleapis.com/auth/gmail.modify"  # read, label, draft
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://gmail.googleapis.com/gmail/v1/users/me"
CALLBACK_PATH = "/api/email/oauth/callback"


class GmailError(RuntimeError):
    pass


class HistoryGone(GmailError):
    """The saved history point is too old for Gmail; search instead."""


def configured() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret)


def connected() -> bool:
    return configured() and bool(get_settings().gmail_refresh_token)


def redirect_uri() -> str:
    return get_settings().hub_public_url.rstrip("/") + CALLBACK_PATH


def auth_url(state: str) -> str:
    s = get_settings()
    return AUTH_URL + "?" + urlencode({
        "client_id": s.google_client_id, "redirect_uri": redirect_uri(),
        "response_type": "code", "scope": SCOPE, "access_type": "offline",
        "prompt": "consent", "include_granted_scopes": "true", "state": state})


def exchange_code(code: str, http: httpx.Client | None = None) -> str:
    """The refresh token for a sign-in code."""
    s = get_settings()
    body = _token({"code": code, "client_id": s.google_client_id,
                   "client_secret": s.google_client_secret, "redirect_uri": redirect_uri(),
                   "grant_type": "authorization_code"}, http)
    token = body.get("refresh_token")
    if not token:
        raise GmailError("Google didn't return a refresh token. Remove the hub's access at "
                         "myaccount.google.com > Security > Third-party access, then connect "
                         "again.")
    return token


def _token(data: dict[str, str], http: httpx.Client | None) -> dict[str, Any]:
    own = http is None
    http = http or httpx.Client(timeout=30)
    try:
        resp = http.post(TOKEN_URL, data=data)
    except httpx.HTTPError as e:
        raise GmailError(f"Google didn't answer ({type(e).__name__}).") from None
    finally:
        if own:
            http.close()
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code >= 400:
        reason = body.get("error_description") or body.get("error") or f"HTTP {resp.status_code}"
        raise GmailError(f"Google refused the sign-in: {reason}. Connect Google again.")
    return body


_tokens: dict[str, tuple[str, float]] = {}  # hash of refresh token -> (access token, expiry)
_lock = threading.Lock()


class Gmail:
    """Calls to the mailbox. Pass `http` (an httpx.Client) in tests."""

    def __init__(self, http: httpx.Client | None = None) -> None:
        if not connected():
            raise GmailError("The hub's mailbox isn't connected. Settings > Email channels, "
                             "then Connect Google on the board's Email panel.")
        self._own = http is None
        self.http = http or httpx.Client(timeout=60)
        self._key = hashlib.sha256(get_settings().gmail_refresh_token.encode()).hexdigest()

    def close(self) -> None:
        if self._own:
            self.http.close()

    def __enter__(self) -> "Gmail":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _access(self, fresh: bool = False) -> str:
        with _lock:
            cached = _tokens.get(self._key)
            if cached and not fresh and cached[1] > time.time() + 60:
                return cached[0]
        s = get_settings()
        body = _token({"refresh_token": s.gmail_refresh_token, "client_id": s.google_client_id,
                       "client_secret": s.google_client_secret,
                       "grant_type": "refresh_token"}, self.http)
        token = body.get("access_token", "")
        with _lock:
            _tokens[self._key] = (token, time.time() + int(body.get("expires_in", 3600)))
        return token

    def _call(self, method: str, path: str, *, params: dict[str, Any] | None = None,
              json: Any = None, raw: bool = False) -> Any:
        for attempt in (0, 1):
            try:
                resp = self.http.request(
                    method, f"{API}/{path}", params=params, json=json,
                    headers={"Authorization": f"Bearer {self._access(fresh=attempt == 1)}"})
            except httpx.HTTPError as e:
                raise GmailError(f"Gmail didn't answer ({type(e).__name__}).") from None
            if resp.status_code != 401:
                break
        if resp.status_code == 404 and path == "history":
            raise HistoryGone("history too old")
        if resp.status_code >= 400:
            try:
                reason = resp.json().get("error", {}).get("message", "")
            except (ValueError, AttributeError):
                reason = ""
            raise GmailError(f"Gmail answered HTTP {resp.status_code}"
                             + (f": {reason}" if reason else "."))
        return resp.content if raw else (resp.json() if resp.content else {})

    # --- reading ------------------------------------------------------------------------------

    def profile(self) -> dict[str, Any]:
        return self._call("GET", "profile")

    def history(self, start_id: str) -> tuple[list[str], str]:
        """Message ids added to the inbox since `start_id`, and the new history id."""
        ids: list[str] = []
        latest, page = start_id, None
        while True:
            params = {"startHistoryId": start_id, "historyTypes": "messageAdded",
                      "labelId": "INBOX", "maxResults": 500}
            if page:
                params["pageToken"] = page
            body = self._call("GET", "history", params=params)
            for h in body.get("history", []):
                for added in h.get("messagesAdded", []):
                    mid = added.get("message", {}).get("id")
                    if mid and mid not in ids:
                        ids.append(mid)
            latest = body.get("historyId", latest)
            page = body.get("nextPageToken")
            if not page:
                return ids, str(latest)

    def search(self, q: str, limit: int = 200) -> list[str]:
        ids: list[str] = []
        page = None
        while len(ids) < limit:
            params: dict[str, Any] = {"q": q, "maxResults": min(100, limit - len(ids))}
            if page:
                params["pageToken"] = page
            body = self._call("GET", "messages", params=params)
            ids += [m["id"] for m in body.get("messages", [])]
            page = body.get("nextPageToken")
            if not page:
                break
        return ids

    def message(self, message_id: str) -> dict[str, Any]:
        return self._call("GET", f"messages/{message_id}", params={"format": "full"})

    def attachment(self, message_id: str, attachment_id: str) -> bytes:
        body = self._call("GET", f"messages/{message_id}/attachments/{attachment_id}")
        return _b64(body.get("data", ""))

    # --- labels and drafts ------------------------------------------------------------------

    def label_id(self, name: str, known: dict[str, Any]) -> str:
        """The id of label `name`, made if missing. `known` caches name -> id (updated)."""
        if known.get(name):
            return known[name]
        for lab in self._call("GET", "labels").get("labels", []):
            if lab.get("name") == name:
                known[name] = lab["id"]
                return lab["id"]
        made = self._call("POST", "labels", json={"name": name, "labelListVisibility":
                                                   "labelShow", "messageListVisibility": "show"})
        known[name] = made["id"]
        return made["id"]

    def add_labels(self, message_id: str, label_ids: list[str]) -> None:
        self._call("POST", f"messages/{message_id}/modify", json={"addLabelIds": label_ids})

    def create_draft(self, mime: bytes, thread_id: str) -> dict[str, Any]:
        raw = base64.urlsafe_b64encode(mime).decode()
        return self._call("POST", "drafts", json={"message": {"raw": raw,
                                                              "threadId": thread_id}})


# --- reading a message -------------------------------------------------------------------------

def _b64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)) if data else b""


@dataclass
class Parsed:
    id: str
    thread_id: str
    label_ids: list[str]
    rfc_id: str = ""
    in_reply_to: str = ""
    references: str = ""
    subject: str = ""
    sender: str = ""  # address, lower case
    sender_name: str = ""
    reply_to: str = ""
    to: list[str] = field(default_factory=list)
    cc: list[str] = field(default_factory=list)
    delivered_to: list[str] = field(default_factory=list)
    list_ids: list[str] = field(default_factory=list)  # e.g. "events.dp.sg"
    auto: bool = False  # an auto-reply, bounce or bulk mail
    received_at: datetime | None = None
    body: str = ""
    attachments: list[dict[str, Any]] = field(default_factory=list)

    def recipients(self) -> set[str]:
        return {*self.to, *self.cc, *self.delivered_to}


def _addresses(values: list[str]) -> list[str]:
    return [a.lower() for _, a in getaddresses(values) if a]


def _html_text(text: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()


def _walk(part: dict[str, Any], plain: list[str], rich: list[str],
          files: list[dict[str, Any]]) -> None:
    mime = (part.get("mimeType") or "").lower()
    body = part.get("body") or {}
    name = part.get("filename") or ""
    if name and body.get("attachmentId"):
        files.append({"filename": name, "mime": mime, "size": int(body.get("size") or 0),
                      "attachment_id": body["attachmentId"]})
    elif mime == "text/plain" and body.get("data"):
        plain.append(_b64(body["data"]).decode("utf-8", "replace"))
    elif mime == "text/html" and body.get("data"):
        rich.append(_html_text(_b64(body["data"]).decode("utf-8", "replace")))
    for sub in part.get("parts") or []:
        _walk(sub, plain, rich, files)


def parse(msg: dict[str, Any]) -> Parsed:
    payload = msg.get("payload") or {}
    headers: dict[str, list[str]] = {}
    for h in payload.get("headers") or []:
        headers.setdefault(h.get("name", "").lower(), []).append(h.get("value", ""))

    def one(name: str) -> str:
        return (headers.get(name) or [""])[0].strip()

    name, sender = parseaddr(one("from"))
    auto_sub = one("auto-submitted").lower()
    precedence = one("precedence").lower()
    plain: list[str] = []
    rich: list[str] = []
    files: list[dict[str, Any]] = []
    _walk(payload, plain, rich, files)
    try:
        received = datetime.fromtimestamp(int(msg.get("internalDate", "0")) / 1000, UTC)
    except (TypeError, ValueError):
        received = None
    reply_to = _addresses(headers.get("reply-to", []))
    return Parsed(
        id=msg.get("id", ""), thread_id=msg.get("threadId", ""),
        label_ids=list(msg.get("labelIds") or []), rfc_id=one("message-id"),
        in_reply_to=one("in-reply-to"), references=one("references"), subject=one("subject"),
        sender=sender.lower(), sender_name=name, reply_to=reply_to[0] if reply_to else "",
        to=_addresses(headers.get("to", [])), cc=_addresses(headers.get("cc", [])),
        delivered_to=_addresses(headers.get("delivered-to", [])),
        list_ids=[m.lower() for v in headers.get("list-id", [])
                  for m in re.findall(r"<([^>]+)>", v)],
        auto=(bool(auto_sub) and auto_sub != "no") or precedence in {"bulk", "junk",
                                                                      "auto_reply"}
        or sender.lower().split("@")[0] in {"mailer-daemon", "postmaster"},
        received_at=received, body="\n\n".join(plain) if plain else "\n\n".join(rich),
        attachments=files)
