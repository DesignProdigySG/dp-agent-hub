"""Read a public web page (or PDF) as plain text, for research agents.

Agents get page text, never raw HTML, and only from the public internet: every host (including
each redirect target) must resolve to public addresses, so a page can't point the hub at its own
network (localhost, the database, cloud metadata). Nothing is logged in to.

The reader says who it is. Sites that refuse automated readers (HTTP 401/403/429) get a
"blocked" error telling the agent to use the search excerpt or another source, and are
remembered for a day so the agent doesn't spend steps retrying them. Pages built with
JavaScript come back nearly empty; when a reader key is set (Settings > Web search) they are
read again through Jina Reader, otherwise the agent is told so.
"""

import asyncio
import ipaddress
import re
import socket
import time
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import get_settings

MAX_BYTES = 1_500_000
MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_CHARS = 20_000
MAX_REDIRECTS = 3
TIMEOUT = 20
THIN_CHARS = 1000  # less text than this from an HTML page: probably built with JavaScript
USER_AGENT = "Mozilla/5.0 (compatible; AgentHubReader/1.0)"
BLOCKED_HOSTS = ("linkedin.com",)  # its terms forbid automated access
BLOCK_SECONDS = 24 * 3600
READER_URL = "https://r.jina.ai/"
_JS_MARKERS = ("enable javascript", "javascript is disabled", "javascript is required",
               "requires javascript", "turn on javascript")
_refused: dict[str, float] = {}  # host -> when to try again


class FetchError(RuntimeError):
    """kind: blocked, not_found, timeout, not_text, too_large, unreachable or error."""

    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind


BLOCKED_MSG = ("{host} refuses automated readers. Don't retry it: quote its search result "
               "excerpt (web_search returns longer excerpts) or find the fact elsewhere.")


def _blocked(host: str) -> FetchError:
    return FetchError(BLOCKED_MSG.format(host=host), "blocked")


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def _resolve(host: str) -> list[str]:
    """Every address the host resolves to (tests replace this)."""
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


async def check_url(url: str) -> None:
    """Raise FetchError unless the URL is http(s) to a host with only public addresses."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("Only http and https web addresses can be read.", "unreachable")
    host = parts.hostname.lower().rstrip(".")
    if any(host == b or host.endswith("." + b) for b in BLOCKED_HOSTS):
        raise FetchError(f"{host} doesn't allow automated reading; skip it.", "blocked")
    if _refused.get(host, 0) > time.monotonic():
        raise _blocked(host)
    try:
        addrs = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            addrs = [ipaddress.ip_address(a.split("%")[0])
                     for a in await asyncio.to_thread(_resolve, host)]
        except (OSError, ValueError):
            raise FetchError(f"Couldn't find the site {host}.", "not_found") from None
    if not addrs or any(not a.is_global or a.is_multicast for a in addrs):
        raise FetchError("That address isn't on the public internet.", "unreachable")


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe",
            "template"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section",
             "article", "blockquote", "td", "th", "dd", "dt"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title = ""
        self._skip = 0
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> tuple[str, str]:
    """(title, readable text) from an HTML page."""
    p = _Text()
    p.feed(html)
    p.close()
    lines = (re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in "".join(p.parts).split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return " ".join(p.title.split()), text


def _pdf_text(data: bytes) -> tuple[str, int]:
    """(text with [Page n] markers, page count) from a PDF."""
    from app.attachments import AttachmentError, extract

    try:
        _, text = extract("page.pdf", data)
    except AttachmentError as e:
        raise FetchError(str(e).replace("page.pdf: ", "This PDF: "), "not_text") from None
    return text, text.count("[Page ")


def _looks_thin(text: str) -> bool:
    low = text.lower()
    return len(text) < THIN_CHARS or (len(text) < 3000 and any(m in low for m in _JS_MARKERS))


async def _via_reader(url: str, http: httpx.AsyncClient) -> str:
    """The page's text through Jina Reader, or "" if no key is set or it fails."""
    key = get_settings().reader_api_key
    if not key:
        return ""
    try:
        resp = await http.get(READER_URL + url, timeout=45, headers={
            "Authorization": f"Bearer {key}", "Accept": "text/plain",
            "X-Return-Format": "text"})
    except httpx.HTTPError:
        return ""
    return resp.text.strip() if resp.status_code == 200 else ""


async def fetch_page(url: str, http: httpx.AsyncClient | None = None,
                     offset: int = 0) -> dict[str, Any]:
    """{url, title, text, truncated[, next_offset, pages, note, via]} for a public page or PDF.
    offset: start further into a long document (use the next_offset returned)."""
    url = url.strip()
    own = http is None
    http = http or httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)
    title, pages, note, via = "", 0, "", ""
    try:
        for _ in range(MAX_REDIRECTS + 1):
            await check_url(url)
            async with http.stream("GET", url, headers={
                    "User-Agent": USER_AGENT, "Accept-Language": "en",
                    "Accept": "text/html,application/xhtml+xml,text/plain,application/pdf"
                    }) as resp:
                if resp.is_redirect and "location" in resp.headers:
                    url = urljoin(url, resp.headers["location"])
                    continue
                if resp.status_code in (401, 403, 429):
                    host = _host(url)
                    _refused[host] = time.monotonic() + BLOCK_SECONDS
                    raise _blocked(host)
                if resp.status_code in (404, 410):
                    raise FetchError("That page doesn't exist (HTTP "
                                     f"{resp.status_code}). Search for its new address.",
                                     "not_found")
                if resp.status_code >= 400:
                    raise FetchError(f"The site answered HTTP {resp.status_code}.")
                kind = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                is_pdf = kind == "application/pdf"
                if not is_pdf and kind not in ("text/html", "text/plain",
                                               "application/xhtml+xml", ""):
                    raise FetchError(f"That page isn't text or PDF ({kind}); it can't be "
                                     "read.", "not_text")
                limit = MAX_PDF_BYTES if is_pdf else MAX_BYTES
                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > limit:
                        break
                if is_pdf and len(body) > limit:
                    raise FetchError("That PDF is over 10 MB; look for a smaller version "
                                     "(a summary or a single chapter).", "too_large")
                raw = bytes(body[:limit])
                break
        else:
            raise FetchError("Too many redirects.")
        if is_pdf:
            text, pages = await asyncio.to_thread(_pdf_text, raw)
        else:
            html = raw.decode(resp.encoding or "utf-8", "replace")
            title, text = html_to_text(html) if kind != "text/plain" else ("", html.strip())
            if kind != "text/plain" and _looks_thin(text):
                better = await _via_reader(url, http)
                if len(better) > len(text):
                    text, via = better, "reader"
                else:
                    note = ("Very little text: this page is probably built with JavaScript. "
                            "Use its search excerpt, or another page with the same facts"
                            + ("." if get_settings().reader_api_key else
                               " (or add a page reader key in Settings > Web search)."))
    except httpx.TimeoutException:
        raise FetchError("The site took too long to answer.", "timeout") from None
    except httpx.HTTPError as e:
        raise FetchError(f"Couldn't read the page ({type(e).__name__}).") from None
    finally:
        if own:
            await http.aclose()
    offset = max(0, offset)
    part = text[offset:offset + MAX_CHARS]
    more = len(text) > offset + MAX_CHARS
    out: dict[str, Any] = {"url": url, "title": title, "text": part, "truncated": more}
    if more:
        out["next_offset"] = offset + MAX_CHARS
    if pages:
        out["pages"] = pages
    if note:
        out["note"] = note
    if via:
        out["via"] = via
    return out
