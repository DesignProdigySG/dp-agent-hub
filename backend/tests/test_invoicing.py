"""The invoicing app connection and the AP/AR agent."""

import asyncio

import httpx
import pytest

from app import invoicing


def run(call, handler, *args, **kw):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await call(*args, http=http, **kw)

    return asyncio.run(go())


@pytest.fixture
def connected(env, monkeypatch):
    monkeypatch.setenv("INVOICING_API_URL", "https://invoices.test/")
    monkeypatch.setenv("INVOICING_API_KEY", "inv-key")
    from app import config

    config.reset_settings()


def test_it_needs_an_address_and_key(env):
    with pytest.raises(invoicing.InvoicingError, match="Settings > Invoicing app"):
        run(invoicing.find_clients, lambda r: httpx.Response(200, json={}), "acme")


def test_the_key_goes_in_a_header_and_reads_pass_through(connected):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"invoices": [{"invoice_number": "INV-1"}]})

    out = run(invoicing.list_invoices, handler, client_id="c1", overdue=True)
    assert out == {"invoices": [{"invoice_number": "INV-1"}]}
    req = seen[0]
    assert req.method == "GET"
    assert str(req.url).startswith("https://invoices.test/api/agent/invoices?")
    assert req.url.params["overdue"] == "1" and req.url.params["client_id"] == "c1"
    assert "status" not in req.url.params  # empty filters aren't sent
    assert req.headers["Authorization"] == "Bearer inv-key"
    assert "inv-key" not in str(req.url)


def test_writes_post_to_the_fixed_flow(connected):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"invoice": {"status": "Draft"}})

    out = run(invoicing.invoice_from_quote, handler, "3f2a-uuid")
    assert out["invoice"]["status"] == "Draft"
    assert (seen[0].method, seen[0].url.path) == ("POST", "/api/agent/quotes/3f2a-uuid/invoice")


def test_bad_ids_never_reach_the_app(connected):
    def handler(request):
        raise AssertionError("should not be called")

    for bad in ["", "../clients", "a/b", "x?y=1"]:
        with pytest.raises(invoicing.InvoicingError, match="valid"):
            run(invoicing.push_to_xero, handler, bad)


def test_errors_are_plain_and_never_include_the_key(connected):
    with pytest.raises(invoicing.InvoicingError) as e:
        run(invoicing.get_invoice, lambda r: httpx.Response(401, json={"error": "x"}), "i1")
    assert "refused the key" in str(e.value) and "inv-key" not in str(e.value)

    with pytest.raises(invoicing.InvoicingError, match="already invoiced"):
        run(invoicing.invoice_from_quote,
            lambda r: httpx.Response(409, json={"error": "This quote is already invoiced."}),
            "q1")

    def down(request):
        raise httpx.ConnectError("boom")

    with pytest.raises(invoicing.InvoicingError, match="didn't answer"):
        run(invoicing.get_quote, down, "q1")


def test_the_tools_report_errors_instead_of_raising(env):
    from app.agents.tools import invoicing_list_quotes

    out = asyncio.run(invoicing_list_quotes.ainvoke({}))
    assert "Invoicing app" in out["error"]


def test_reads_run_freely_and_the_three_writes_need_approval():
    from app.agents.tools import HUB_TOOLS, needs_approval, risk_of

    risk = {t.name: risk_of(t) for t in HUB_TOOLS if t.name.startswith("invoicing_")}
    writes = {n for n, r in risk.items() if r != "read"}
    assert writes == {"invoicing_invoice_from_quote", "invoicing_push_to_xero",
                      "invoicing_quote_from_email"}
    assert all(r == "write" and needs_approval(r, "approve_writes")
               for n, r in risk.items() if n in writes)
    assert len(risk) == 9


def test_the_ap_ar_preset_reads_but_never_writes_the_tracker_or_sends(client):
    from app import presets
    from app.agents import registry
    from app.agents.tools import HUB_TOOLS, risk_of

    assert asyncio.run(presets.install("ap_ar")) == ("ap_ar", "created")
    agent = registry.get("ap_ar")
    assert set(agent.tools) <= {t.name for t in HUB_TOOLS}
    # reads the tracker, drafts replies; never writes the tracker, sends, or goes on the web
    assert "read_tracker" in agent.tools and "update_tracker" not in agent.tools
    assert not any(t.startswith(("web_", "fetch_", "send_")) for t in agent.tools)
    risk = {t.name: risk_of(t) for t in HUB_TOOLS}
    assert sorted(t for t in agent.tools if risk[t] != "read") == [
        "email_draft_reply", "hand_off", "invoicing_invoice_from_quote",
        "invoicing_push_to_xero", "invoicing_quote_from_email"]
    assert "no flow" in agent.instructions.lower()


def test_pools_are_read_per_client(connected):
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"pools": [{"id": "p1", "name": "FY27 MDF",
                                                    "balance": 12000}]})

    out = run(invoicing.list_pools, handler, "c1")
    assert out["pools"][0]["name"] == "FY27 MDF"
    assert seen[0].url.path == "/api/agent/pools" and seen[0].url.params["client_id"] == "c1"
    with pytest.raises(invoicing.InvoicingError, match="valid client"):
        run(invoicing.list_pools, handler, "../x")


def test_the_events_page_says_when_the_app_isnt_connected(client):
    assert "Settings > Invoicing app" in client.get("/api/tracker/clients?q=acme").json()["error"]
    assert "error" in client.get("/api/tracker/pools?client_id=c1").json()


def test_update_refreshes_an_installed_preset_and_keeps_added_tools(client):
    from sqlmodel import select

    from app import presets
    from app.agents import registry
    from app.db import AuditEntry, session

    assert presets.update("ap_ar") == ("ap_ar", "missing")
    asyncio.run(presets.install("ap_ar"))
    registry.update("ap_ar", {"instructions": "old text", "tools": ["invoicing_find_client",
                                                                    "web_search"]}, None)
    assert asyncio.run(presets.install("ap_ar"))[1] == "unchanged"  # install never overwrites
    assert presets.update("ap_ar") == ("ap_ar", "updated")
    agent = registry.get("ap_ar")
    assert agent.instructions == presets.PRESETS["ap_ar"].agent["instructions"]
    assert "web_search" in agent.tools and "invoicing_quote_from_email" in agent.tools
    with session() as s:
        entry = s.exec(select(AuditEntry).where(AuditEntry.kind == "agent_updated")).all()[-1]
    assert entry.data["previous"]["instructions"] == "old text"
    assert presets.update("ap_ar") == ("ap_ar", "unchanged")
