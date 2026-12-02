"""The event tracker: everyone signed in can read it; the admin creates events and edits by hand.

Hand edits go through `tracker.apply` with source "manual", so they're in the change log too.
"""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import tracker
from app.security import require_admin, require_viewer

viewer = APIRouter(dependencies=[Depends(require_viewer)])
admin = APIRouter(dependencies=[Depends(require_admin)])


class ManualUpdate(BaseModel):
    summary: str = Field(default="", max_length=2000)
    plan: list[tracker.PlanChange] = Field(default_factory=list)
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
                plan=body.plan, open_new=body.new_open_items,
                open_update=body.open_item_updates, decision=body.decision)


@admin.delete("/tracker/events/{event_id}/plan/{item_id}", status_code=204)
def remove_plan_item(event_id: str, item_id: str) -> None:
    _run(tracker.remove_plan_item, event_id, item_id)
