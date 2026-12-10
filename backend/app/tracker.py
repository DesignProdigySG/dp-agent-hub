"""The event tracker: each event's plan, open items and change log, kept in the hub.

Only the Event Producer is given the write tool, and it proposes one update per email, which a
person approves (and can edit) first. Every applied update writes its own change-log row here,
so the log can't be skipped. A value marked "locked" (e.g. a signed venue booking), and a
confirmed headcount, only change when the update says `unlock`, which makes such changes stand
out in the approval.

Plan lines sit in standard areas (AREAS; a line can be in several). Guests and billing
references belong to the event itself. Proof (files and links) hangs off the event or a line;
the files are handled in app/tracker_proof.py.

The daily digest is worked out here in code, not by a model, so overdue and due-today lists
are exact.
"""

import os
import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlmodel import col, select

from app.db import (
    OpenItem,
    PlanItem,
    TrackerChange,
    TrackerEvent,
    TrackerProof,
    Vendor,
    audit,
    session,
)
from app.events.schema import utcnow

PlanStatus = Literal["locked", "estimate", "open"]
HeadcountStatus = Literal["estimate", "confirmed"]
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


# The plan's areas. A line can sit in several (a venue package that includes lunch is
# Venue + Catering). Guests and billing references are not areas: they belong to the event.
AREAS = ("Venue", "Catering", "AV", "Transport", "Activities", "Décor & branding",
         "Gifts & merchandise", "Talent & entertainment", "Event coordination & management",
         "On-site support", "Other")
_ALIASES = {
    "audio visual": "AV", "audiovisual": "AV", "av production": "AV", "production": "AV",
    "food": "Catering", "f&b": "Catering", "food and beverage": "Catering",
    "transportation": "Transport", "logistics": "Transport",
    "activity": "Activities", "decor": "Décor & branding", "branding": "Décor & branding",
    "gifts": "Gifts & merchandise", "merchandise": "Gifts & merchandise",
    "door gifts": "Gifts & merchandise", "talent": "Talent & entertainment",
    "entertainment": "Talent & entertainment",
    "event coordination": "Event coordination & management",
    "event management": "Event coordination & management",
    "coordination": "Event coordination & management",
    "on site": "On-site support", "onsite": "On-site support", "manpower": "On-site support",
}
_NOT_AREAS = ("Guests and billing references (quote, invoice and PO numbers, payment terms) "
              "are not plan areas: set them in the update's event section.")


def _fold(s: str) -> str:
    """Lowercase letters and digits only, accents dropped: "Décor & Branding" → "decorbranding"."""
    plain = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", plain.lower())


_AREA_BY_FOLD = {_fold(a): a for a in AREAS} | {_fold(k): v for k, v in _ALIASES.items()}


def normalize_areas(areas: list[str]) -> list[str]:
    """The standard areas named, tidied ("av" → "AV") and in the standard order."""
    out: list[str] = []
    bad: list[str] = []
    for a in areas:
        std = _AREA_BY_FOLD.get(_fold(a))
        if std is None:
            bad.append(_clean(a))
        elif std not in out:
            out.append(std)
    if bad:
        hint = f" {_NOT_AREAS}" if any(_fold(b) in {"guests", "finance"} for b in bad) else ""
        raise TrackerError(f"Unknown area(s): {', '.join(bad)}. Use the standard areas: "
                           f"{', '.join(AREAS)}.{hint}")
    if not out:
        raise TrackerError(f"Each plan line needs at least one area: {', '.join(AREAS)}.")
    return sorted(out, key=AREAS.index)


def area_key(areas: list[str]) -> str:
    return " + ".join(areas)


def _area_order(areas: list[str]) -> int:
    return min((AREAS.index(a) for a in areas if a in AREAS), default=len(AREAS))


def _url_or_empty(v: str | None) -> str | None:
    if v is not None and v.strip() and not re.match(r"^https?://\S+$", v.strip()):
        raise ValueError("must be a link starting with https:// (or empty)")
    return v


class EventIn(BaseModel):
    id: str = Field(description="Short slug, e.g. acme-gala-2027")
    name: str = Field(min_length=1, max_length=200)
    client: str = Field(default="", max_length=200)
    event_date: date | None = None
    status: Literal["active", "closed"] = "active"
    notes: str = Field(default="", max_length=5000)
    currency: str = Field(default="SGD", pattern=r"^[A-Z]{3}$",
                          description="What the plan's costs are in, e.g. SGD")
    headcount: int | None = Field(default=None, ge=0, le=1_000_000)
    headcount_status: HeadcountStatus = "estimate"
    dietary: str = Field(default="", max_length=2000)
    guest_list_url: str = Field(default="", max_length=1000)
    guest_notes: str = Field(default="", max_length=4000)
    client_po: str = Field(default="", max_length=200)
    quote_numbers: list[str] = Field(default_factory=list, max_length=50)
    invoice_numbers: list[str] = Field(default_factory=list, max_length=50)
    payment_terms: str = Field(default="", max_length=200)
    client_id: str = Field(default="", max_length=100,
                           description="The invoicing app's client id (picked from its list)")
    pool_id: str = Field(default="", max_length=100,
                         description="The client's budget pool (e.g. MDF) this event draws on")
    pool_name: str = Field(default="", max_length=300)
    end_date: date | None = Field(default=None, description="Last day, for multi-day events")

    _url = field_validator("guest_list_url")(_url_or_empty)


class ProofLinkIn(BaseModel):
    url: str = Field(max_length=1000, pattern=r"^https://\S+$",
                     description="An https link, e.g. the Gmail thread or a Drive file")
    note: str = Field(default="", max_length=300, description="What it shows, briefly")


class PlanChange(BaseModel):
    id: str | None = Field(
        default=None, description="An existing line's id (from read_tracker): updates that "
                                  "line. Leave out to add a new line.")
    areas: list[str] = Field(
        default_factory=list, max_length=len(AREAS),
        description="Standard areas for a new line (several if one supplier covers more than "
                    "one, e.g. Venue + Catering): " + ", ".join(AREAS) + ". With an id, "
                    "only to move the line.")
    field: str = Field(default="", max_length=120,
                       description="The attribute, e.g. 'room' or 'screen size'")
    value: str | None = Field(
        default=None, max_length=2000,
        description="The new value, as stated by the source. Leave out to keep it.")
    status: PlanStatus | None = Field(
        default=None, description="locked = confirmed in writing; estimate = provisional; "
                                  "open = still to decide. Leave out to keep it (new: open).")
    unlock: bool = Field(default=False,
                         description="Must be true to change a value that is currently locked")
    proof_links: list[ProofLinkIn] = Field(
        default_factory=list, max_length=5,
        description="Links that back this line up, e.g. the email thread it came from")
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
    vendor_id: str | None = Field(
        default=None, max_length=40,
        description="Who supplies this line: a vendor id from find_vendors. Leave out to keep "
                    "it; an empty string removes it. Only link a vendor that is clearly the "
                    "one in the source.")

    @model_validator(mode="before")
    @classmethod
    def _one_area(cls, data: Any) -> Any:
        """The old shape, one `area`, still works (e.g. an approval made before areas)."""
        if isinstance(data, dict) and data.get("area") and not data.get("areas"):
            data = {**data, "areas": [data["area"]]}
        return data


class EventChange(BaseModel):
    """What one update changes on the event itself: guests and billing references."""

    headcount: int | None = Field(default=None, ge=0, le=1_000_000,
                                  description="Expected guests, as a number")
    headcount_status: HeadcountStatus | None = Field(
        default=None, description="confirmed (in writing; then changing it needs unlock) or "
                                  "estimate")
    dietary: str | None = Field(default=None, max_length=2000,
                                description="The dietary breakdown, e.g. '8 veg, 3 halal'")
    guest_list_url: str | None = Field(default=None, max_length=1000,
                                       description="Link to the guest list or RSVP form")
    guest_notes: str | None = Field(default=None, max_length=4000,
                                    description="VIPs, accessibility needs, dress code...")
    client_po: str | None = Field(default=None, max_length=200,
                                  description="The client's PO number")
    payment_terms: str | None = Field(default=None, max_length=200,
                                      description="e.g. '50% deposit, balance 30 days'")
    add_quote_numbers: list[str] = Field(
        default_factory=list, max_length=10,
        description="DP quote numbers to add, e.g. Q-0045 (added, never replaced)")
    add_invoice_numbers: list[str] = Field(
        default_factory=list, max_length=10,
        description="Client invoice numbers to add, e.g. INV-0123 (added, never replaced)")
    unlock: bool = Field(default=False,
                         description="Must be true to change a confirmed headcount")
    proof_links: list[ProofLinkIn] = Field(
        default_factory=list, max_length=5,
        description="Links that back up the event-level facts, e.g. the email thread")

    _url = field_validator("guest_list_url")(_url_or_empty)


EVENT_TEXT = ("dietary", "guest_list_url", "guest_notes", "client_po", "payment_terms")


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


def proof_out(p: TrackerProof) -> dict[str, Any]:
    return {"id": p.id, "plan_item_id": p.plan_item_id, "kind": p.kind,
            "filename": p.filename, "mime": p.mime, "size": p.size, "url": p.url,
            "note": p.note, "added_by": p.added_by,
            "created_at": p.created_at.isoformat() if p.created_at else None}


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
        _check_dates(ev)
        db.add(ev)
        db.commit()
        db.refresh(ev)
    audit("tracker_event_created", ev.name, data={"event_id": ev.id})
    return event_out(ev)


LOGGED_EVENT_FIELDS = ("headcount", "headcount_status", *EVENT_TEXT, "quote_numbers",
                       "invoice_numbers", "pool_name", "end_date")


def _check_dates(ev: TrackerEvent) -> None:
    if ev.end_date and ev.event_date and ev.end_date < ev.event_date:
        raise TrackerError("The end date is before the event date.")
    if ev.end_date and not ev.event_date:
        raise TrackerError("Set the event date before an end date.")


def _show(v: Any) -> str:
    if isinstance(v, list):
        v = ", ".join(v)
    s = "none" if v in (None, "") else str(v)
    return s if len(s) <= 80 else s[:79] + "…"


def _event_line(name: str, old: Any, new: Any) -> str:
    what = f"Event / {'funding' if name == 'pool_name' else name.replace('_', ' ')}"
    return f"{what}: {_show(new)}" if old in (None, "", []) else \
        f"{what}: {_show(old)} → {_show(new)}"


def update_event(event_id: str, body: EventIn) -> dict[str, Any]:
    """A person edits the event on the Events page. Guest and billing changes go in the
    change log, like any other change."""
    now = utcnow()
    touched: list[str] = []
    with session() as db:
        ev = _event(db, event_id)
        for k, v in body.model_dump(exclude={"id"}, exclude_unset=True).items():
            if isinstance(v, str):
                v = v.strip()
            if k in ("quote_numbers", "invoice_numbers"):
                v = list(dict.fromkeys(_clean(x) for x in v if x.strip()))
            if k in LOGGED_EVENT_FIELDS and getattr(ev, k) != v:
                touched.append(_event_line(k, getattr(ev, k), v))
            setattr(ev, k, v)
        _check_dates(ev)
        ev.updated_at = now
        db.add(ev)
        if touched:
            db.add(TrackerChange(event_id=ev.id, source="manual", summary="; ".join(touched),
                                 fields=touched, at=now))
        db.commit()
        db.refresh(ev)
    audit("tracker_event_updated", ev.name, data={"event_id": ev.id})
    return event_out(ev)


def list_events(today: date | None = None) -> list[dict[str, Any]]:
    """Every event with the numbers its tile shows: open and overdue items, the plan's money
    (totals), how many lines are locked, and locked lines with no proof."""
    today = today or local_today()
    with session() as db:
        events = db.exec(select(TrackerEvent)).all()
        items = db.exec(select(OpenItem).where(OpenItem.status == "open")).all()
        lines = db.exec(select(PlanItem)).all()
        proven = set(db.exec(select(TrackerProof.plan_item_id)
                             .where(col(TrackerProof.plan_item_id).is_not(None))).all())
    by_event: dict[str, list[PlanItem]] = {}
    for p in lines:
        by_event.setdefault(p.event_id, []).append(p)
    out = []
    for ev in events:
        mine = [i for i in items if i.event_id == ev.id]
        plan = by_event.get(ev.id, [])
        out.append({**event_out(ev), "open_items": len(mine),
                    "overdue": sum(1 for i in mine if i.due_date and i.due_date < today),
                    "totals": totals(plan, ev.currency), "lines": len(plan),
                    "locked": sum(1 for p in plan if p.status == "locked"),
                    "locked_without_proof": sum(1 for p in plan if p.status == "locked"
                                                and p.id not in proven)})
    # active first, then soonest event date
    return sorted(out, key=lambda e: (e["status"] != "active", e["event_date"] or "9999"))


def calendar(start: date, end: date, today: date | None = None) -> dict[str, Any]:
    """What the Calendar shows from the tracker between two dates (inclusive): each event on
    its days, and each open item on its due date."""
    if end < start:
        raise TrackerError("The end of the range is before its start.")
    if (end - start).days > 400:
        raise TrackerError("Ask for at most about a year at a time.")
    today = today or local_today()
    with session() as db:
        events = db.exec(select(TrackerEvent).where(col(TrackerEvent.event_date).is_not(None),
                                                    TrackerEvent.event_date <= end)).all()
        due = db.exec(select(OpenItem).where(OpenItem.status == "open",
                                             OpenItem.due_date >= start,
                                             OpenItem.due_date <= end)).all()
        names = {e.id: e.name for e in db.exec(select(TrackerEvent)).all()}
    shown = [e for e in events if (e.end_date or e.event_date) >= start]
    return {
        "events": [{"id": e.id, "name": e.name, "client": e.client, "status": e.status,
                    "event_date": e.event_date.isoformat(),
                    "end_date": (e.end_date or e.event_date).isoformat()}
                   for e in sorted(shown, key=lambda e: e.event_date)],
        "due": [{"id": i.id, "event_id": i.event_id, "event_name": names.get(i.event_id, ""),
                 "what": i.what, "who_owes": i.who_owes, "due_date": i.due_date.isoformat(),
                 "overdue": i.due_date < today}
                for i in sorted(due, key=lambda i: i.due_date)],
    }


def snapshot(event_id: str, today: date | None = None) -> dict[str, Any]:
    today = today or local_today()
    with session() as db:
        ev = _event(db, event_id)
        plan = db.exec(select(PlanItem).where(PlanItem.event_id == ev.id)).all()
        items = db.exec(select(OpenItem).where(OpenItem.event_id == ev.id)).all()
        changes = db.exec(select(TrackerChange).where(TrackerChange.event_id == ev.id)
                          .order_by(col(TrackerChange.at).desc()).limit(RECENT_CHANGES)).all()
        proofs = db.exec(select(TrackerProof).where(TrackerProof.event_id == ev.id)
                         .order_by(col(TrackerProof.created_at))).all()
        used = {p.vendor_id for p in plan if p.vendor_id}
        vendors = {v.id: {"id": v.id, "name": v.name, "status": v.status}
                   for v in db.exec(select(Vendor).where(col(Vendor.id).in_(used)))} \
            if used else {}
    order = {"open": 0, "done": 1, "cancelled": 2}
    by_line: dict[str | None, list[dict[str, Any]]] = {}
    for pr in proofs:
        by_line.setdefault(pr.plan_item_id, []).append(proof_out(pr))
    return {
        "event": event_out(ev),
        "totals": totals(plan, ev.currency),
        "plan": [{**p.model_dump(mode="json"), "proof": by_line.get(p.id, []),
                  "standard": all(a in AREAS for a in p.areas),
                  "vendor": vendors.get(p.vendor_id or "")}
                 for p in sorted(plan, key=lambda p: (_area_order(p.areas), _key(p.area),
                                                      _key(p.field)))],
        "proof": by_line.get(None, []),
        "locked_without_proof": sum(1 for p in plan
                                    if p.status == "locked" and not by_line.get(p.id)),
        "areas": list(AREAS),
        "open_items": [{**i.model_dump(mode="json"),
                        "overdue": bool(i.status == "open" and i.due_date
                                        and i.due_date < today)}
                       for i in sorted(items, key=lambda i: (order.get(i.status, 3),
                                                             i.due_date or date.max))],
        "changes": [c.model_dump(mode="json") for c in changes],
    }


# --- updates -------------------------------------------------------------------------------------


def _line_key(area: str, field: str) -> tuple[str, str]:
    return _key(area), _key(field)


def apply(event_id: str, *, source: str, summary: str = "",
          plan: list[PlanChange] | None = None, open_new: list[NewOpenItem] | None = None,
          open_update: list[OpenItemUpdate] | None = None,
          event: EventChange | dict | None = None, decision: str = "",
          agent_id: str | None = None, task_id: str | None = None) -> dict[str, Any]:
    """Apply one update: plan changes, event-level changes and open items together, plus its
    change-log row. Everything is checked first; on any problem nothing is written."""
    try:  # tools may hand these over as dicts (e.g. after a person edits the approval)
        plan = [PlanChange.model_validate(p) for p in plan or []]
        open_new = [NewOpenItem.model_validate(p) for p in open_new or []]
        open_update = [OpenItemUpdate.model_validate(p) for p in open_update or []]
        event = EventChange.model_validate(event) if event else None
    except ValueError as e:
        raise TrackerError(f"Invalid update: {e}") from None
    if not (plan or open_new or open_update or event):
        raise TrackerError("Nothing to change: give plan changes, event changes or open items.")
    now = utcnow()
    who = agent_id or "person"
    touched: list[str] = []
    writes: list[Any] = []
    with session() as db:
        ev = _event(db, event_id)
        lines = db.exec(select(PlanItem).where(PlanItem.event_id == ev.id)).all()
        by_id = {p.id: p for p in lines}
        by_key = {_line_key(p.area, p.field): p for p in lines}
        seen: set[str] = set()
        for ch in plan:
            if ch.id:
                item = by_id.get(ch.id.strip())
                if item is None:
                    raise TrackerError(f"No plan line {ch.id!r} on {ev.id}. read_tracker "
                                       "lists the lines with their ids.")
                is_new = False
            else:
                if not ch.areas or not _clean(ch.field):
                    raise TrackerError("A new plan line needs areas and a field (or give an "
                                       "existing line's id to update it).")
                areas = normalize_areas(ch.areas)
                item = by_key.get(_line_key(area_key(areas), ch.field))
                is_new = item is None
                if is_new:
                    item = PlanItem(event_id=ev.id, areas=areas, area=area_key(areas),
                                    field=_clean(ch.field))
                    by_key[_line_key(item.area, item.field)] = item
            label = f"{item.area} / {item.field}"
            if item.id in seen:
                raise TrackerError(f"{label} appears twice in one update.")
            seen.add(item.id)
            before_len = len(touched)

            if not is_new and (ch.areas or _clean(ch.field)):  # moving or renaming a line
                areas = normalize_areas(ch.areas) if ch.areas else list(item.areas)
                fld = _clean(ch.field) or item.field
                k = _line_key(area_key(areas), fld)
                if k != _line_key(item.area, item.field):
                    other = by_key.get(k)
                    if other is not None and other.id != item.id:
                        raise TrackerError(f"There is already a line {other.area} / "
                                           f"{other.field}; update that one by its id.")
                    by_key.pop(_line_key(item.area, item.field), None)
                    item.areas, item.area, item.field = areas, area_key(areas), fld
                    by_key[k] = item
                    new_label = f"{item.area} / {item.field}"
                    touched.append(f"{label} → {new_label}")
                    label = new_label

            value = ch.value.strip() if ch.value is not None else item.value
            status = ch.status or ("open" if is_new else item.status)
            if (not is_new and item.status == "locked" and not ch.unlock
                    and (value != item.value or status != "locked")):
                raise TrackerError(
                    f"{label} is locked at {item.value!r}. Changing it needs unlock: true, "
                    "and say why in the summary.")
            if not is_new and value != item.value:
                touched.append(f"{label}: {item.value} → {value}")
            if not is_new and status != item.status:
                touched.append(f"{label}: {item.status} → {status}")
            item.value, item.status = value, status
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
            if ch.vendor_id is not None and (ch.vendor_id.strip() or None) != item.vendor_id:
                vid = ch.vendor_id.strip() or None
                vendor = db.get(Vendor, vid) if vid else None
                if vid and vendor is None:
                    raise TrackerError(f"No vendor {vid!r}. find_vendors lists them with "
                                       "their ids.")
                old = db.get(Vendor, item.vendor_id) if item.vendor_id else None
                item.vendor_id = vid
                touched.append(f"{label}: vendor "
                               + (f"{old.name} → " if old else "")
                               + (vendor.name if vendor else "removed"))
            for link in ch.proof_links:
                writes.append(TrackerProof(event_id=ev.id, plan_item_id=item.id, kind="link",
                                           url=link.url, note=_clean(link.note),
                                           added_by=who, created_at=now))
                touched.append(f"{label}: proof link added")
            if is_new:
                touched.insert(before_len, label)
            elif len(touched) == before_len:
                touched.append(label)  # restated as it was: still worth a line in the log
            item.last_source, item.updated_at = _clean(source)[:200], now
            writes.append(item)

        if event:
            e = event
            if (ev.headcount_status == "confirmed" and not e.unlock
                    and ((e.headcount is not None and e.headcount != ev.headcount)
                         or e.headcount_status == "estimate")):
                raise TrackerError(
                    f"The headcount is confirmed at {ev.headcount}. Changing it needs "
                    "unlock: true in the event section, and say why in the summary.")
            for name in ("headcount", "headcount_status", *EVENT_TEXT):
                new = getattr(e, name)
                if new is None:
                    continue
                new = new.strip() if isinstance(new, str) else new
                if new != getattr(ev, name):
                    touched.append(_event_line(name, getattr(ev, name), new))
                    setattr(ev, name, new)
            for name, adds in (("quote_numbers", e.add_quote_numbers),
                               ("invoice_numbers", e.add_invoice_numbers)):
                have = list(getattr(ev, name) or [])
                known = {n.lower() for n in have}
                fresh = [n for n in dict.fromkeys(_clean(x) for x in adds)
                         if n and n.lower() not in known]
                if fresh:
                    setattr(ev, name, have + fresh)  # a new list, so the change is saved
                    touched.append(f"Event / {name.replace('_', ' ')}: + {', '.join(fresh)}")
            for link in e.proof_links:
                writes.append(TrackerProof(event_id=ev.id, kind="link", url=link.url,
                                           note=_clean(link.note), added_by=who,
                                           created_at=now))
                touched.append("Event: proof link added")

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
        # its proof is still evidence: it moves to the event, saying where it came from
        for pr in db.exec(select(TrackerProof).where(TrackerProof.plan_item_id == item.id)):
            pr.plan_item_id = None
            pr.note = f"(was on {label}) {pr.note}".strip()[:300]
            db.add(pr)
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
