"""The event tracker: each event's plan, open items and change log, kept in the hub.

Only the Event Producer is given the write tool, and it proposes one update per email, which a
person approves (and can edit) first. Every applied update writes its own change-log row here,
so the log can't be skipped. A value marked "locked" (e.g. a confirmed headcount) only changes
when the update says `unlock`, which makes such changes stand out in the approval.

The daily digest is worked out here in code, not by a model, so overdue and due-today lists
are exact.
"""

import os
import re
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlmodel import col, select

from app.db import OpenItem, PlanItem, TrackerChange, TrackerEvent, audit, session
from app.events.schema import utcnow

PlanStatus = Literal["locked", "estimate", "open"]
OpenStatus = Literal["open", "done", "cancelled"]
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,59}$")
RECENT_CHANGES = 20


def local_today() -> date:
    """Today where the events run (TRACKER_TIMEZONE, Singapore by default), so "overdue" and
    "due today" turn over at local midnight, not UTC's."""
    tz = ZoneInfo(os.environ.get("TRACKER_TIMEZONE") or "Asia/Singapore")
    return utcnow().astimezone(tz).date()


class TrackerError(ValueError):
    def __init__(self, message: str, status: int = 422):
        self.status = status
        super().__init__(message)


class EventIn(BaseModel):
    id: str = Field(description="Short slug, e.g. acme-gala-2027")
    name: str = Field(min_length=1, max_length=200)
    client: str = Field(default="", max_length=200)
    event_date: date | None = None
    status: Literal["active", "closed"] = "active"
    notes: str = Field(default="", max_length=5000)
    currency: str = Field(default="SGD", pattern=r"^[A-Z]{3}$",
                          description="What the plan's costs are in, e.g. SGD")


class PlanChange(BaseModel):
    area: str = Field(min_length=1, max_length=60,
                      description="Part of the event, e.g. Venue, AV, Catering, Guests")
    field: str = Field(min_length=1, max_length=120,
                       description="The attribute, e.g. 'headcount' or 'screen size'")
    value: str = Field(max_length=2000, description="The new value, as stated by the source")
    status: PlanStatus = Field(
        default="open", description="locked = confirmed in writing; estimate = provisional; "
                                    "open = still to decide")
    unlock: bool = Field(default=False,
                         description="Must be true to change a value that is currently locked")
    supplier_cost: float | None = Field(
        default=None, ge=0, le=1e11,
        description="What DP pays the supplier for this line, excl. GST, in the event's "
                    "currency, exactly as the supplier stated it. Leave out (or null) to "
                    "keep the current cost.")
    client_cost: float | None = Field(
        default=None, ge=0, le=1e11,
        description="What DP charges the client for this line, excl. GST, in the event's "
                    "currency, exactly as DP's quote states it. Leave out (or null) to keep "
                    "the current cost.")
    clear_costs: list[Literal["supplier_cost", "client_cost"]] = Field(
        default_factory=list, description="Costs to remove from this line (rarely needed)")


class NewOpenItem(BaseModel):
    what: str = Field(min_length=1, max_length=500, description="What we're waiting for")
    who_owes: str = Field(default="", max_length=200, description="Who owes it")
    due_date: date | None = Field(default=None, description="YYYY-MM-DD, if known")


class OpenItemUpdate(BaseModel):
    id: str = Field(description="The open item's id (from read_tracker)")
    status: OpenStatus | None = None
    due_date: date | None = None
    who_owes: str | None = Field(default=None, max_length=200)
    chased: bool = Field(default=False, description="True if it was chased again (adds 1)")


COSTS = ("supplier_cost", "client_cost")


def _money(v: float | None) -> str:
    return "none" if v is None else f"{v:,.2f}"


def _key(s: str) -> str:
    return " ".join(s.split()).lower()


def _clean(s: str) -> str:
    return " ".join(s.split())


def _event(db, event_id: str) -> TrackerEvent:
    ev = db.get(TrackerEvent, (event_id or "").strip().lower())
    if ev is None:
        raise TrackerError(f"No event {event_id!r}. Use read_tracker with no id to list them.",
                           404)
    return ev


def event_out(ev: TrackerEvent) -> dict[str, Any]:
    return ev.model_dump(mode="json")


# --- events ------------------------------------------------------------------------------------


def create_event(body: EventIn) -> dict[str, Any]:
    slug = body.id.strip().lower()
    if not SLUG_RE.match(slug):
        raise TrackerError("The id must be 2-60 lowercase letters, digits or dashes, "
                           "e.g. acme-gala-2027.")
    with session() as db:
        if db.get(TrackerEvent, slug) is not None:
            raise TrackerError(f"There is already an event {slug!r}.", 409)
        ev = TrackerEvent(**{**body.model_dump(), "id": slug})
        db.add(ev)
        db.commit()
        db.refresh(ev)
    audit("tracker_event_created", ev.name, data={"event_id": ev.id})
    return event_out(ev)


def update_event(event_id: str, body: EventIn) -> dict[str, Any]:
    with session() as db:
        ev = _event(db, event_id)
        for k, v in body.model_dump(exclude={"id"}).items():
            setattr(ev, k, v)
        ev.updated_at = utcnow()
        db.add(ev)
        db.commit()
        db.refresh(ev)
    audit("tracker_event_updated", ev.name, data={"event_id": ev.id})
    return event_out(ev)


def list_events(today: date | None = None) -> list[dict[str, Any]]:
    today = today or local_today()
    with session() as db:
        events = db.exec(select(TrackerEvent)).all()
        items = db.exec(select(OpenItem).where(OpenItem.status == "open")).all()
    out = []
    for ev in events:
        mine = [i for i in items if i.event_id == ev.id]
        out.append({**event_out(ev), "open_items": len(mine),
                    "overdue": sum(1 for i in mine if i.due_date and i.due_date < today)})
    # active first, then soonest event date
    return sorted(out, key=lambda e: (e["status"] != "active", e["event_date"] or "9999"))


def snapshot(event_id: str, today: date | None = None) -> dict[str, Any]:
    today = today or local_today()
    with session() as db:
        ev = _event(db, event_id)
        plan = db.exec(select(PlanItem).where(PlanItem.event_id == ev.id)).all()
        items = db.exec(select(OpenItem).where(OpenItem.event_id == ev.id)).all()
        changes = db.exec(select(TrackerChange).where(TrackerChange.event_id == ev.id)
                          .order_by(col(TrackerChange.at).desc()).limit(RECENT_CHANGES)).all()
    order = {"open": 0, "done": 1, "cancelled": 2}
    return {
        "event": event_out(ev),
        "totals": totals(plan, ev.currency),
        "plan": [p.model_dump(mode="json")
                 for p in sorted(plan, key=lambda p: (_key(p.area), _key(p.field)))],
        "open_items": [{**i.model_dump(mode="json"),
                        "overdue": bool(i.status == "open" and i.due_date
                                        and i.due_date < today)}
                       for i in sorted(items, key=lambda i: (order.get(i.status, 3),
                                                             i.due_date or date.max))],
        "changes": [c.model_dump(mode="json") for c in changes],
    }


# --- updates -------------------------------------------------------------------------------------


def apply(event_id: str, *, source: str, summary: str = "",
          plan: list[PlanChange] | None = None, open_new: list[NewOpenItem] | None = None,
          open_update: list[OpenItemUpdate] | None = None, decision: str = "",
          agent_id: str | None = None, task_id: str | None = None) -> dict[str, Any]:
    """Apply one update: plan changes and open items together, plus its change-log row.
    Everything is checked first; on any problem nothing is written."""
    try:  # tools may hand these over as dicts (e.g. after a person edits the approval)
        plan = [PlanChange.model_validate(p) for p in plan or []]
        open_new = [NewOpenItem.model_validate(p) for p in open_new or []]
        open_update = [OpenItemUpdate.model_validate(p) for p in open_update or []]
    except ValueError as e:
        raise TrackerError(f"Invalid update: {e}") from None
    if not (plan or open_new or open_update):
        raise TrackerError("Nothing to change: give plan changes or open items.")
    now = utcnow()
    touched: list[str] = []
    with session() as db:
        ev = _event(db, event_id)
        existing = {(_key(p.area), _key(p.field)): p
                    for p in db.exec(select(PlanItem).where(PlanItem.event_id == ev.id)).all()}
        seen: set[tuple[str, str]] = set()
        writes: list[PlanItem] = []
        for ch in plan:
            k = (_key(ch.area), _key(ch.field))
            if not all(k):
                raise TrackerError("Each plan change needs an area and a field.")
            if k in seen:
                raise TrackerError(f"{ch.area} / {ch.field} appears twice in one update.")
            seen.add(k)
            item = existing.get(k)
            if item is None:
                item = PlanItem(event_id=ev.id, area=_clean(ch.area), field=_clean(ch.field))
            elif (item.status == "locked" and not ch.unlock
                  and (item.value != ch.value.strip() or ch.status != "locked")):
                raise TrackerError(
                    f"{item.area} / {item.field} is locked at {item.value!r}. Changing it "
                    "needs unlock: true, and say why in the summary.")
            label = f"{item.area} / {item.field}"
            old = item.value if k in existing else None
            item.value, item.status = ch.value.strip(), ch.status
            item.last_source, item.updated_at = _clean(source)[:200], now
            writes.append(item)
            touched.append(label if old is None or old == item.value
                           else f"{label}: {old} → {item.value}")
            for name in COSTS:  # a cost changes only when given, or cleared by name
                if name in ch.clear_costs:
                    new = None
                elif getattr(ch, name) is not None:
                    new = round(getattr(ch, name), 2)
                else:
                    continue
                before = getattr(item, name)
                setattr(item, name, new)
                if before != new:
                    what = name.replace("_", " ")
                    touched.append(f"{label}: {what} {_money(new)}" if before is None else
                                   f"{label}: {what} {_money(before)} → {_money(new)}")

        mine = {i.id: i for i in db.exec(select(OpenItem).where(OpenItem.event_id == ev.id))}
        for up in open_update:
            item = mine.get(up.id)
            if item is None:
                raise TrackerError(f"No open item {up.id!r} on {ev.id}.")
            if up.status:
                item.status = up.status
            if up.due_date:
                item.due_date = up.due_date
            if up.who_owes is not None:
                item.who_owes = _clean(up.who_owes)
            if up.chased:
                item.chase_count += 1
            item.updated_at = now
            writes.append(item)
            touched.append(f"Open item: {item.what[:80]}"
                           + (f" ({item.status})" if up.status else "")
                           + (" (chased)" if up.chased else ""))
        for new in open_new:
            item = OpenItem(event_id=ev.id, what=new.what.strip(), who_owes=_clean(new.who_owes),
                            due_date=new.due_date)
            writes.append(item)
            touched.append(f"New open item: {item.what[:80]}")

        change = TrackerChange(event_id=ev.id, source=_clean(source)[:200] or "manual",
                               summary=summary.strip() or "; ".join(touched)[:2000],
                               fields=touched, decision=decision.strip(),
                               agent_id=agent_id, task_id=task_id, at=now)
        ev.updated_at = now
        for w in [*writes, change, ev]:
            db.add(w)
        db.commit()
        change_id = change.id
    audit("tracker_updated", f"{ev.id}: {change.summary[:200]}", agent_id=agent_id,
          task_id=task_id, data={"event_id": ev.id, "change_id": change_id,
                                 "fields": touched})
    return {"event_id": ev.id, "change_id": change_id, "applied": touched,
            "confirmation": f"Updated the tracker for {ev.id}: {len(touched)} change(s)."}


def totals(plan: list[PlanItem], currency: str) -> dict[str, Any]:
    """The plan's money, added up in code: what DP pays suppliers, what it charges the client,
    and the margin between them. Lines missing a cost are counted, so a margin built on a
    half-costed plan says so."""
    supplier = [p.supplier_cost for p in plan if p.supplier_cost is not None]
    client = [p.client_cost for p in plan if p.client_cost is not None]
    s, c = round(sum(supplier), 2), round(sum(client), 2)
    costed = [p for p in plan if p.supplier_cost is not None or p.client_cost is not None]
    return {
        "currency": currency,
        "supplier_cost": s,
        "client_cost": c,
        "margin": round(c - s, 2),
        "margin_pct": round((c - s) / c * 100, 1) if c else None,
        "lines_with_costs": len(costed),
        "missing_supplier_cost": sum(1 for p in costed if p.supplier_cost is None),
        "missing_client_cost": sum(1 for p in costed if p.client_cost is None),
    }


def remove_plan_item(event_id: str, item_id: str) -> None:
    """A person deletes a plan line by hand; logged like any other change."""
    with session() as db:
        ev = _event(db, event_id)
        item = db.get(PlanItem, item_id)
        if item is None or item.event_id != ev.id:
            raise TrackerError("No such plan item.", 404)
        label = f"{item.area} / {item.field}"
        db.delete(item)
        db.add(TrackerChange(event_id=ev.id, source="manual", summary=f"Removed {label}",
                             fields=[label]))
        db.commit()
    audit("tracker_updated", f"{ev.id}: removed {label}", data={"event_id": ev.id})


# --- the daily digest ------------------------------------------------------------------------


def digest(today: date | None = None, now: datetime | None = None) -> dict[str, Any]:
    """What a person should look at this morning, across active events."""
    now = now or utcnow()
    today = today or local_today()
    since = now - timedelta(hours=24)
    with session() as db:
        events = {e.id: e for e in db.exec(select(TrackerEvent)
                                           .where(TrackerEvent.status == "active")).all()}
        items = db.exec(select(OpenItem).where(OpenItem.status == "open")).all()
        changes = db.exec(select(TrackerChange).where(TrackerChange.at >= since)
                          .order_by(col(TrackerChange.at))).all()

    def item(i: OpenItem) -> dict[str, Any]:
        return {"event_id": i.event_id, "event": events[i.event_id].name, "id": i.id,
                "what": i.what, "who_owes": i.who_owes,
                "due_date": i.due_date.isoformat() if i.due_date else None,
                "chase_count": i.chase_count}

    live = [i for i in items if i.event_id in events]
    return {
        "today": today.isoformat(),
        "events": [{"id": e.id, "name": e.name,
                    "event_date": e.event_date.isoformat() if e.event_date else None,
                    "days_to_go": (e.event_date - today).days if e.event_date else None}
                   for e in sorted(events.values(), key=lambda e: e.event_date or date.max)],
        "changed_last_24h": [{"event_id": c.event_id, "at": c.at.isoformat(),
                              "source": c.source, "summary": c.summary}
                             for c in changes if c.event_id in events],
        "overdue": [item(i) for i in live if i.due_date and i.due_date < today],
        "due_today": [item(i) for i in live if i.due_date == today],
        "chased_twice_or_more": [item(i) for i in live if i.chase_count >= 2],
    }
