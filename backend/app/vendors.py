"""The vendor database: suppliers DP works with, and what working with them is like.

People keep it (the Events page); agents read it (find_vendors) and link plan lines to a vendor
through the Event Producer's approved updates. A vendor's history isn't typed in: it is worked
out from the plan lines that name them, so it grows with every event.
"""

import re
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator
from sqlmodel import col, select

from app.db import PlanItem, TrackerEvent, Vendor, audit, session
from app.events.schema import utcnow
from app.tracker import AREAS, TrackerError, normalize_areas

VendorStatus = Literal["preferred", "ok", "avoid"]
HISTORY = 20  # recent plan lines shown per vendor


class VendorIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    services: list[str] = Field(default_factory=list, max_length=len(AREAS),
                                description="Standard plan areas they supply")
    contact_name: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=60)
    website: str = Field(default="", max_length=500)
    payment_terms: str = Field(default="", max_length=300)
    turnaround: str = Field(default="", max_length=300)
    rating: int | None = Field(default=None, ge=1, le=5)
    status: VendorStatus = "ok"
    notes: str = Field(default="", max_length=10_000)

    @field_validator("website")
    @classmethod
    def _site(cls, v: str) -> str:
        v = v.strip()
        if v and not re.match(r"^https?://\S+$", v):
            raise ValueError("must start with https:// (or be empty)")
        return v

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip()
        if v and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
            raise ValueError("isn't an email address")
        return v


def _clean(v: VendorIn) -> dict[str, Any]:
    data = v.model_dump()
    for k, val in data.items():
        if isinstance(val, str):
            data[k] = val.strip()
    data["services"] = normalize_areas(data["services"]) if data["services"] else []
    return data


def vendor_out(v: Vendor, used: int | None = None) -> dict[str, Any]:
    out = v.model_dump(mode="json")
    if used is not None:
        out["lines"] = used
    return out


def _usage() -> dict[str, int]:
    with session() as db:
        ids = db.exec(select(PlanItem.vendor_id).where(col(PlanItem.vendor_id).is_not(None)))
        counts: dict[str, int] = {}
        for vid in ids:
            counts[vid] = counts.get(vid, 0) + 1
    return counts


def _fold(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower()).strip()


def search(q: str = "", area: str = "", status: str = "") -> list[dict[str, Any]]:
    """Vendors matching words in their name, services, contact or notes; preferred first."""
    want = normalize_areas([area])[0] if area.strip() else ""
    words = _fold(q).split()
    with session() as db:
        rows = db.exec(select(Vendor)).all()
    used = _usage()
    out = []
    for v in rows:
        if want and want not in v.services:
            continue
        if status and v.status != status:
            continue
        hay = _fold(" ".join([v.name, " ".join(v.services), v.contact_name, v.email,
                              v.website, v.notes]))
        if all(w in hay for w in words):
            out.append(vendor_out(v, used.get(v.id, 0)))
    rank = {"preferred": 0, "ok": 1, "avoid": 2}
    return sorted(out, key=lambda v: (rank.get(v["status"], 3), v["name"].lower()))


def history(vendor_id: str, limit: int = HISTORY) -> list[dict[str, Any]]:
    """The plan lines this vendor supplies, newest event first."""
    with session() as db:
        lines = db.exec(select(PlanItem).where(PlanItem.vendor_id == vendor_id)).all()
        events = {e.id: e for e in db.exec(select(TrackerEvent).where(
            col(TrackerEvent.id).in_({p.event_id for p in lines})))} if lines else {}
    rows = []
    for p in lines:
        ev = events.get(p.event_id)
        rows.append({"event_id": p.event_id, "event": ev.name if ev else p.event_id,
                     "client": ev.client if ev else "",
                     "event_date": ev.event_date.isoformat() if ev and ev.event_date else None,
                     "line_id": p.id, "area": p.area, "field": p.field, "value": p.value,
                     "status": p.status, "supplier_cost": p.supplier_cost,
                     "currency": ev.currency if ev else ""})
    rows.sort(key=lambda r: r["event_date"] or date.min.isoformat(), reverse=True)
    return rows[:limit]


def get(vendor_id: str) -> dict[str, Any]:
    with session() as db:
        v = db.get(Vendor, vendor_id)
    if v is None:
        raise TrackerError("No such vendor.", 404)
    hist = history(vendor_id, limit=200)
    return {**vendor_out(v, len(hist)), "history": hist,
            "events": len({h["event_id"] for h in hist})}


def _same_name(db, name: str, but: str | None = None) -> Vendor | None:
    folded = _fold(name)
    return next((v for v in db.exec(select(Vendor)).all()
                 if _fold(v.name) == folded and v.id != but), None)


def create(body: VendorIn) -> dict[str, Any]:
    data = _clean(body)
    with session() as db:
        if (other := _same_name(db, data["name"])) is not None:
            raise TrackerError(f"There is already a vendor called {other.name}.", 409)
        v = Vendor(**data)
        db.add(v)
        db.commit()
        db.refresh(v)
    audit("vendor_created", v.name, data={"vendor_id": v.id})
    return vendor_out(v, 0)


def update(vendor_id: str, body: VendorIn) -> dict[str, Any]:
    data = _clean(body)
    with session() as db:
        v = db.get(Vendor, vendor_id)
        if v is None:
            raise TrackerError("No such vendor.", 404)
        if (other := _same_name(db, data["name"], but=v.id)) is not None:
            raise TrackerError(f"There is already a vendor called {other.name}.", 409)
        for k, val in data.items():
            setattr(v, k, val)
        v.updated_at = utcnow()
        db.add(v)
        db.commit()
        db.refresh(v)
    audit("vendor_updated", v.name, data={"vendor_id": v.id})
    return vendor_out(v)


def delete(vendor_id: str) -> None:
    """Remove a vendor no plan line uses (their history would otherwise be lost)."""
    with session() as db:
        v = db.get(Vendor, vendor_id)
        if v is None:
            raise TrackerError("No such vendor.", 404)
        lines = db.exec(select(PlanItem).where(PlanItem.vendor_id == vendor_id)).all()
        if lines:
            events = sorted({p.event_id for p in lines})
            raise TrackerError(f"{v.name} is on {len(lines)} plan line(s) "
                               f"({', '.join(events[:5])}). Take them off those lines first, "
                               "or mark the vendor 'avoid' instead.", 409)
        db.delete(v)
        db.commit()
    audit("vendor_deleted", v.name, data={"vendor_id": vendor_id})


def for_agent(q: str = "", area: str = "") -> dict[str, Any]:
    """What find_vendors returns: matching vendors with their notes and recent work."""
    try:
        found = search(q, area)
    except TrackerError as e:
        return {"error": str(e)}
    out = []
    for v in found[:10]:
        recent = history(v["id"], limit=5)
        out.append({k: v[k] for k in ("id", "name", "services", "status", "rating",
                                      "contact_name", "email", "phone", "website",
                                      "payment_terms", "turnaround", "notes") if v.get(k)}
                   | {"recent_work": [f"{h['event']} ({h['event_date'] or 'no date'}): "
                                      f"{h['area']} / {h['field']} = {h['value']} "
                                      f"[{h['status']}]" for h in recent]})
    return {"vendors": out, **({"more": len(found) - 10} if len(found) > 10 else {}),
            **({} if out else {"note": "No vendor matches. Search with fewer words, or "
                                       "without an area."})}
