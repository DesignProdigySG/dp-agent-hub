"""DP's quotation and invoicing app, through its agent API (app/api/agent/* in that repo).

Only fixed flows exist there: find clients, list a client's budget pools (MDF), read quotes
and invoices, turn a quote-request email into draft quotes, turn a quote into a draft
invoice, push a draft invoice to Xero as a draft, refresh an invoice from Xero. The app does all
the arithmetic; the hub only relays. The key (Settings > Invoicing app) travels in the
Authorization header, never the URL, and errors never include it.
"""

from typing import Any
from urllib.parse import quote

import httpx

from app.config import get_settings


class InvoicingError(RuntimeError):
    pass


def _ident(value: str, what: str) -> str:
    value = (value or "").strip()
    if not value or len(value) > 64 or not all(c.isalnum() or c in "-_" for c in value):
        raise InvoicingError(f"That isn't a valid {what} id. Look it up first.")
    return quote(value, safe="")


async def _call(method: str, path: str, params: dict[str, Any] | None = None,
                http: httpx.AsyncClient | None = None, body: dict | None = None) -> dict:
    s = get_settings()
    base = (s.invoicing_api_url or "").rstrip("/")
    if not base or not s.invoicing_api_key:
        raise InvoicingError("The invoicing app isn't connected. Add its address and key in "
                             "Settings > Invoicing app.")
    own = http is None
    http = http or httpx.AsyncClient(timeout=60)
    try:
        resp = await http.request(
            method, f"{base}/api/agent/{path}",
            params={k: v for k, v in (params or {}).items() if v not in (None, "")},
            json=body,
            headers={"Authorization": f"Bearer {s.invoicing_api_key}",
                     "Accept": "application/json"})
    except httpx.HTTPError as e:
        raise InvoicingError(f"The invoicing app didn't answer ({type(e).__name__}).") from None
    finally:
        if own:
            await http.aclose()
    try:
        body = resp.json()
    except ValueError:
        body = {}
    if resp.status_code == 401:
        raise InvoicingError("The invoicing app refused the key. Check Settings > Invoicing app.")
    if resp.status_code >= 400:
        detail = body.get("error") if isinstance(body, dict) else None
        raise InvoicingError(detail or f"The invoicing app answered HTTP {resp.status_code}.")
    return body if isinstance(body, dict) else {}


async def find_clients(q: str = "", **kw) -> dict:
    return await _call("GET", "clients", {"q": q.strip()[:100]}, **kw)


async def list_pools(client_id: str, **kw) -> dict:
    """The client's budget pools (e.g. MDF), as a tree with each pool's live balance."""
    return await _call("GET", "pools", {"client_id": _ident(client_id, "client")}, **kw)


async def list_quotes(client_id: str = "", status: str = "", q: str = "", **kw) -> dict:
    params = {"status": status, "q": q.strip()[:100],
              "client_id": _ident(client_id, "client") if client_id else ""}
    return await _call("GET", "quotes", params, **kw)


async def get_quote(quote_id: str, **kw) -> dict:
    return await _call("GET", f"quotes/{_ident(quote_id, 'quote')}", **kw)


async def list_invoices(client_id: str = "", status: str = "", overdue: bool = False,
                        **kw) -> dict:
    params = {"status": status, "overdue": "1" if overdue else "",
              "client_id": _ident(client_id, "client") if client_id else ""}
    return await _call("GET", "invoices", params, **kw)


async def get_invoice(invoice_id: str, **kw) -> dict:
    return await _call("GET", f"invoices/{_ident(invoice_id, 'invoice')}", **kw)


async def invoice_from_quote(quote_id: str, **kw) -> dict:
    return await _call("POST", f"quotes/{_ident(quote_id, 'quote')}/invoice", **kw)


async def push_to_xero(invoice_id: str, **kw) -> dict:
    return await _call("POST", f"invoices/{_ident(invoice_id, 'invoice')}/xero", **kw)


async def quote_from_email(email: dict[str, Any], **kw) -> dict:
    """Hand a quote-request email to the app's own email-to-quote pipeline (client matching,
    extraction, draft quotes or the unmatched queue). `email`: subject, from, body,
    received_at, hub_ref (so one email never makes quotes twice) and attachments
    [{filename, mime, data_base64}]."""
    return await _call("POST", "quotes/from-email", body=email, **kw)


async def refresh_from_xero(invoice_id: str, **kw) -> dict:
    return await _call("POST", f"invoices/{_ident(invoice_id, 'invoice')}/xero-refresh", **kw)
