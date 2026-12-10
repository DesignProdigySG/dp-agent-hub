"""The vendor database: people keep it, plan lines link to it, agents read it."""

import asyncio
from types import SimpleNamespace

import pytest


def _vendor(name="Bright AV", **over):
    from app import vendors

    return vendors.create(vendors.VendorIn(name=name, **over))


def test_vendors_are_kept_tidy_and_searched_preferred_first(db):
    from app import tracker, vendors

    a = _vendor("Bright AV", services=["av", "Décor & branding"], status="ok",
                payment_terms=" 30 days ", notes="Great crew, slow quotes")
    b = _vendor("Atlas Screens", services=["AV"], status="preferred", rating=5)
    _vendor("Cheap Chairs", services=["Venue"], status="avoid")
    assert a["services"] == ["AV", "Décor & branding"] and a["payment_terms"] == "30 days"
    assert a["id"].startswith("ven_")

    found = vendors.search(area="AV")
    assert [v["name"] for v in found] == ["Atlas Screens", "Bright AV"]
    assert [v["name"] for v in vendors.search("slow quotes")] == ["Bright AV"]
    assert [v["name"] for v in vendors.search(status="avoid")] == ["Cheap Chairs"]

    with pytest.raises(tracker.TrackerError, match="already a vendor"):
        _vendor("bright  av")
    with pytest.raises(tracker.TrackerError, match="already a vendor"):
        vendors.update(b["id"], vendors.VendorIn(name="Bright AV"))
    with pytest.raises(ValueError):
        vendors.VendorIn(name="x", website="javascript:alert(1)")
    with pytest.raises(ValueError):
        vendors.VendorIn(name="x", email="not an email")


def test_a_plan_line_links_its_vendor_and_builds_its_history(db):
    from app import tracker, vendors

    v = _vendor("Bright AV", services=["AV"])
    tracker.create_event(tracker.EventIn(id="gala", name="Gala", client="Acme",
                                         event_date="2027-03-14"))
    tracker.apply("gala", source="Quote", plan=[
        {"area": "AV", "field": "screen", "value": "4m LED", "status": "estimate",
         "supplier_cost": 1200, "vendor_id": v["id"]}])
    snap = tracker.snapshot("gala")
    line = snap["plan"][0]
    assert line["vendor"] == {"id": v["id"], "name": "Bright AV", "status": "ok"}

    got = vendors.get(v["id"])
    assert got["events"] == 1 and got["history"][0]["event"] == "Gala"
    assert got["history"][0]["supplier_cost"] == 1200

    with pytest.raises(tracker.TrackerError, match="plan line"):
        vendors.delete(v["id"])
    with pytest.raises(tracker.TrackerError, match="No vendor 'ven_nope'"):
        tracker.apply("gala", source="x", plan=[{"id": line["id"], "vendor_id": "ven_nope"}])

    # "" takes the vendor off the line; then the vendor can go
    out = tracker.apply("gala", source="x", plan=[{"id": line["id"], "vendor_id": ""}])
    assert any("vendor" in a for a in out["applied"])
    assert tracker.snapshot("gala")["plan"][0]["vendor"] is None
    vendors.delete(v["id"])
    with pytest.raises(tracker.TrackerError, match="No such vendor"):
        vendors.get(v["id"])


def test_find_vendors_reads_and_update_tracker_links(db):
    from app import tracker
    from app.agents.tools import HUB_TOOLS, find_vendors, risk_of, update_tracker

    assert {t.name: risk_of(t) for t in HUB_TOOLS}["find_vendors"] == "read"
    v = _vendor("Bright AV", services=["AV"], status="preferred", turnaround="3 days")
    out = asyncio.run(find_vendors.coroutine(query="bright", area="AV"))
    [hit] = out["vendors"]
    assert hit["id"] == v["id"] and hit["turnaround"] == "3 days" and hit["recent_work"] == []
    assert "note" in asyncio.run(find_vendors.coroutine(query="nobody"))

    tracker.create_event(tracker.EventIn(id="gala", name="Gala"))
    runtime = SimpleNamespace(state={"agent_id": "event_producer", "task_id": "tsk_1"})
    res = asyncio.run(update_tracker.coroutine(
        "gala", "Email from Bright AV", "Quote in", runtime,
        plan=[tracker.PlanChange(area="AV", field="screen", value="4m LED", status="estimate",
                                 vendor_id=v["id"])]))
    assert res["event_id"] == "gala", res
    assert tracker.snapshot("gala")["plan"][0]["vendor"]["name"] == "Bright AV"
    out = asyncio.run(find_vendors.coroutine(query="bright"))
    assert out["vendors"][0]["recent_work"][0].startswith("Gala")


def test_vendor_routes_viewers_read_admin_writes(client, anon):
    r = client.post("/api/vendors", json={"name": "Bright AV", "services": ["AV"]})
    assert r.status_code == 201, r.text
    vid = r.json()["id"]
    assert client.post("/api/vendors", json={"name": "Bright AV"}).status_code == 409
    assert client.post("/api/vendors", json={"name": "x", "rating": 9}).status_code == 422
    r = client.put(f"/api/vendors/{vid}", json={"name": "Bright AV", "services": ["AV"],
                                                  "status": "preferred"})
    assert r.status_code == 200 and r.json()["status"] == "preferred"
    assert client.get("/api/vendors?area=AV").json()[0]["id"] == vid
    assert client.get(f"/api/vendors/{vid}").json()["history"] == []
    assert client.get("/api/vendors/ven_nope").status_code == 404
    assert client.get("/api/tracker/areas").json()[:3] == ["Venue", "Catering", "AV"]

    client.post("/api/auth/logout")
    assert anon.post("/api/vendors", json={"name": "y"}).status_code == 401
    assert anon.delete(f"/api/vendors/{vid}").status_code == 401
