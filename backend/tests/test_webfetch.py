"""fetch_page: public pages only, as plain text."""

import asyncio

import httpx
import pytest

from app import webfetch

PUBLIC = "93.184.216.34"
ADDRESSES = {"site.test": [PUBLIC], "inside.test": ["10.0.0.5"], "mixed.test": [PUBLIC, "::1"]}


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    def resolve(host):
        if host not in ADDRESSES:
            raise OSError("not found")
        return ADDRESSES[host]

    monkeypatch.setattr(webfetch, "_resolve", resolve)
    webfetch._refused.clear()


def fetch(url, handler, **kw):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await webfetch.fetch_page(url, http=http, **kw)

    return asyncio.run(run())


def html(body, **kw):
    return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"},
                          text=body, **kw)


PAGE = """<html><head><title> Laptop  reviews </title><style>.x{}</style></head>
<body><nav>Home | Products</nav><h1>What buyers say</h1>
<p>Battery &amp; support were <b>disappointing</b>.</p><script>track()</script>
<ul><li>Too heavy</li><li>Slow repairs</li></ul><footer>(c) 2026</footer></body></html>"""


def test_a_page_comes_back_as_readable_text():
    out = fetch("https://site.test/reviews", lambda r: html(PAGE))
    assert out["title"] == "Laptop reviews"
    assert "Battery & support were disappointing." in out["text"]
    assert "Too heavy" in out["text"] and "Slow repairs" in out["text"]
    for hidden in ("track()", "Home | Products", "(c) 2026", ".x{}"):
        assert hidden not in out["text"]
    assert out["truncated"] is False


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://169.254.169.254/latest/meta-data/", "http://[::1]/",
    "http://10.1.2.3/", "file:///etc/passwd", "ftp://site.test/", "http://inside.test/",
    "http://mixed.test/", "http://nowhere.test/", "https://www.linkedin.com/in/someone"])
def test_only_the_public_internet_is_reachable(url):
    def never(request):
        raise AssertionError(f"should not have requested {request.url}")

    with pytest.raises(webfetch.FetchError):
        fetch(url, never)


def test_redirect_targets_are_checked_too():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://inside.test/admin"})

    with pytest.raises(webfetch.FetchError, match="public internet"):
        fetch("https://site.test/go", handler)
    assert seen == ["https://site.test/go"]


def test_safe_redirects_are_followed_a_few_times_only():
    def handler(request):
        if request.url.path == "/final":
            return html("<p>arrived</p>")
        return httpx.Response(301, headers={"location": "/final"})

    assert fetch("https://site.test/start", handler)["url"] == "https://site.test/final"
    loop = lambda r: httpx.Response(302, headers={"location": "/again"})  # noqa: E731
    with pytest.raises(webfetch.FetchError, match="redirects"):
        fetch("https://site.test/again", loop)


def make_pdf(pages):
    """A small valid PDF with one line of text per page."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None,
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream.decode()}\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                    f"/Resources << /Font << /F1 3 0 R >> >> /Contents {len(objs)} 0 R >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return out


def test_long_pages_are_read_in_parts_and_binaries_refused():
    long = "<p>" + "word " * 6_000 + "</p>"  # 30,000 characters: two parts
    out = fetch("https://site.test/", lambda r: html(long))
    assert out["truncated"] is True and len(out["text"]) == webfetch.MAX_CHARS
    rest = fetch("https://site.test/", lambda r: html(long), offset=out["next_offset"])
    assert rest["truncated"] is False and "next_offset" not in rest and rest["text"]
    zip_ = lambda r: httpx.Response(200, headers={"content-type": "application/zip"},  # noqa: E731
                                    content=b"PK")
    with pytest.raises(webfetch.FetchError, match="isn't text") as e:
        fetch("https://site.test/a.zip", zip_)
    assert e.value.kind == "not_text"


def test_pdfs_are_read_with_page_markers():
    data = make_pdf(["Revenue grew 12 percent", "Data centres in Singapore"])
    pdf = lambda r: httpx.Response(200, headers={"content-type": "application/pdf"},  # noqa: E731
                                   content=data)
    out = fetch("https://site.test/annual-report.pdf", pdf)
    assert out["pages"] == 2
    assert "[Page 1]" in out["text"] and "Revenue grew 12 percent" in out["text"]
    assert "Data centres in Singapore" in out["text"]
    broken = lambda r: httpx.Response(200, headers={"content-type": "application/pdf"},  # noqa: E731
                                      content=b"%PDF-1.4 not really")
    with pytest.raises(webfetch.FetchError, match="PDF"):
        fetch("https://site.test/broken.pdf", broken)


def test_sites_that_refuse_readers_are_reported_and_not_asked_again():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(403)

    with pytest.raises(webfetch.FetchError, match="refuses automated readers") as e:
        fetch("https://site.test/reviews", handler)
    assert e.value.kind == "blocked"
    with pytest.raises(webfetch.FetchError) as again:
        fetch("https://site.test/other-page", handler)
    assert again.value.kind == "blocked" and calls == ["/reviews"]
    with pytest.raises(webfetch.FetchError) as gone:
        fetch("https://site.test/old", lambda r: httpx.Response(404))
    assert gone.value.kind == "blocked"  # same host, still remembered


def test_missing_pages_and_server_errors_say_so():
    with pytest.raises(webfetch.FetchError, match="doesn't exist") as e:
        fetch("https://site.test/old", lambda r: httpx.Response(404))
    assert e.value.kind == "not_found"
    with pytest.raises(webfetch.FetchError, match="500"):
        fetch("https://site.test/", lambda r: httpx.Response(500))


SPA = "<html><title>App</title><body><div id=root></div><noscript>Enable JavaScript</noscript>" \
      "<p>Loading...</p></body></html>"


def test_javascript_pages_get_a_note_without_a_reader_key(env):
    def handler(request):
        assert request.url.host == "site.test", "no reader key: nothing else is called"
        return html(SPA)

    out = fetch("https://site.test/app", handler)
    assert out["text"] == "Loading..." and "JavaScript" in out["note"]
    assert "Settings" in out["note"] and "via" not in out


def test_javascript_pages_are_read_through_the_reader_when_a_key_is_set(env, monkeypatch):
    monkeypatch.setenv("READER_API_KEY", "reader-key")
    from app import config

    config.reset_settings()
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.host == "r.jina.ai":
            return httpx.Response(200, text="Title: App\n\nThe full rendered page text. " * 20)
        return html(SPA)

    out = fetch("https://site.test/app", handler)
    assert out["via"] == "reader" and "full rendered page text" in out["text"]
    reader = seen[-1]
    assert str(reader.url) == "https://r.jina.ai/https://site.test/app"
    assert reader.headers["Authorization"] == "Bearer reader-key"
    # a normal page never goes to the reader
    seen.clear()
    fetch("https://site.test/reviews", lambda r: seen.append(r) or html(PAGE + "<p>" + "x " * 800))
    assert [r.url.host for r in seen] == ["site.test"]


def test_a_failing_reader_falls_back_to_the_note(env, monkeypatch):
    monkeypatch.setenv("READER_API_KEY", "reader-key")
    from app import config

    config.reset_settings()

    def handler(request):
        if request.url.host == "r.jina.ai":
            return httpx.Response(402, text="no credit")
        return html(SPA)

    out = fetch("https://site.test/app", handler)
    assert "note" in out and "via" not in out


def test_the_tool_reports_errors_to_the_agent_instead_of_raising(env):
    from app.agents.tools import fetch_page

    out = asyncio.run(fetch_page.ainvoke({"url": "http://127.0.0.1:8000/api"}))
    assert "error" in out and out["url"] == "http://127.0.0.1:8000/api"
    assert out["error_kind"] == "unreachable"
