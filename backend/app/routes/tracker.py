"""The event tracker: everyone signed in can read it; the admin creates events and edits by hand.

Hand edits go through `tracker.apply` with source "manual", so they're in the change log too.
"""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from app import invoicing, tracker, tracker_proof, vendors
from app.security import require_admin, require_viewer

viewer = APIRouter(dependencies=[Depends(require_viewer)])
admin = APIRouter(dependencies=[Depends(require_admin)])


class ManualUpdate(BaseModel):
    summary: str = Field(default="", max_length=2000)
    plan: list[tracker.PlanChange] = Field(default_factory=list)
    event: tracker.EventChange | None = None
    new_open_items: list[tracker.NewOpenItem] = Field(default_factory=list)
    open_item_updates: list[tracker.OpenItemUpdate] = Field(default_factory=list)
    decision: str = Field(default="", max_length=2000)


def _run(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except tracker.TrackerError as e:
        raise HTTPException(e.status, str(e)) from None


@viewer.get("/tracker/events")
def list_events() -> list[dict[str, Any]]:
    return tracker.list_events()


@viewer.get("/tracker/events/{event_id}")
def get_event(event_id: str) -> dict[str, Any]:
    return _run(tracker.snapshot, event_id)


@admin.post("/tracker/events", status_code=201)
def create_event(body: tracker.EventIn) -> dict[str, Any]:
    return _run(tracker.create_event, body)


@admin.put("/tracker/events/{event_id}")
def update_event(event_id: str, body: tracker.EventIn) -> dict[str, Any]:
    return _run(tracker.update_event, event_id, body)


@admin.post("/tracker/events/{event_id}/update")
def manual_update(event_id: str, body: ManualUpdate) -> dict[str, Any]:
    """A person's own edit: same checks as an agent's (a locked value needs unlock)."""
    return _run(tracker.apply, event_id, source="manual", summary=body.summary,
                plan=body.plan, event=body.event, open_new=body.new_open_items,
                open_update=body.open_item_updates, decision=body.decision)


@admin.delete("/tracker/events/{event_id}/plan/{item_id}", status_code=204)
def remove_plan_item(event_id: str, item_id: str) -> None:
    _run(tracker.remove_plan_item, event_id, item_id)


@viewer.get("/tracker/calendar")
def calendar(start: Annotated[date, Query(alias="from")],
             end: Annotated[date, Query(alias="to")]) -> dict[str, Any]:
    """Events on their days and open items on their due dates, for the Calendar."""
    return _run(tracker.calendar, start, end)


# --- the invoicing app: clients and their budget pools (read-only) ---------------------------


async def _invoicing(fn, *args) -> dict[str, Any]:
    try:
        return await fn(*args)
    except invoicing.InvoicingError as e:  # e.g. not connected: the page says so
        return {"error": str(e)}


@viewer.get("/tracker/clients")
async def invoicing_clients(q: str = "") -> dict[str, Any]:
    return await _invoicing(invoicing.find_clients, q)


@viewer.get("/tracker/pools")
async def invoicing_pools(client_id: str) -> dict[str, Any]:
    return await _invoicing(invoicing.list_pools, client_id)


# --- vendors ----------------------------------------------------------------------------------


@viewer.get("/tracker/areas")
def areas() -> list[str]:
    """The standard plan areas, in order (also what a vendor's services are)."""
    return list(tracker.AREAS)


@viewer.get("/vendors")
def list_vendors(q: str = "", area: str = "", status: str = "") -> list[dict[str, Any]]:
    return _run(vendors.search, q, area, status)


@viewer.get("/vendors/{vendor_id}")
def get_vendor(vendor_id: str) -> dict[str, Any]:
    return _run(vendors.get, vendor_id)


@admin.post("/vendors", status_code=201)
def create_vendor(body: vendors.VendorIn) -> dict[str, Any]:
    return _run(vendors.create, body)


@admin.put("/vendors/{vendor_id}")
def update_vendor(vendor_id: str, body: vendors.VendorIn) -> dict[str, Any]:
    return _run(vendors.update, vendor_id, body)


@admin.delete("/vendors/{vendor_id}", status_code=204)
def delete_vendor(vendor_id: str) -> None:
    _run(vendors.delete, vendor_id)


# --- proof ------------------------------------------------------------------------------------


@admin.post("/tracker/events/{event_id}/proof/file", status_code=201)
async def add_proof_file(event_id: str, file: UploadFile, plan_item_id: str = Form(""),
                         note: str = Form("")) -> dict[str, Any]:
    data = await file.read(tracker_proof.MAX_BYTES + 1)
    return _run(tracker_proof.add_file, event_id, file.filename or "proof", data,
                plan_item_id=plan_item_id or None, note=note)


class ProofLink(BaseModel):
    url: str = Field(max_length=1000)
    note: str = Field(default="", max_length=300)
    plan_item_id: str = ""


@admin.post("/tracker/events/{event_id}/proof/link", status_code=201)
def add_proof_link(event_id: str, body: ProofLink) -> dict[str, Any]:
    return _run(tracker_proof.add_link, event_id, body.url,
                plan_item_id=body.plan_item_id or None, note=body.note)


@viewer.get("/tracker/proof/{proof_id}")
def view_proof(proof_id: str) -> Response:
    """The file itself, for signed-in people only. Images and PDFs open in the browser;
    anything else downloads. (A link proof has no file: the page opens its url.)"""
    pr, path = _run(tracker_proof.get, proof_id)
    if path is None:
        raise HTTPException(404, "this proof is a link, not a file")
    inline = pr.mime in tracker_proof.INLINE
    return FileResponse(path, media_type=pr.mime, filename=pr.filename,
                        content_disposition_type="inline" if inline else "attachment",
                        headers={"X-Content-Type-Options": "nosniff",
                                 "Cache-Control": "private, max-age=300"})


@admin.delete("/tracker/proof/{proof_id}", status_code=204)
def remove_proof(proof_id: str) -> None:
    _run(tracker_proof.remove, proof_id)
