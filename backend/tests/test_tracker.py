"""The event tracker: one approved update per email, its own change log, locked values."""

import asyncio
from datetime import date, timedelta

import pytest
from sqlmodel import select


def _event(client, slug="acme-gala-2027", **over):
    body = {"id": slug, "name": "Acme Gala", "client": "Acme", "event_date": "2027-03-14",
            **over}
    r = client.post("/api/tracker/events", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_one_update_writes_plan_open_items_and_exactly_one_log_row(db):
    from app import tracker
    from app.db import AuditEntry, session

    tracker.create_event(tracker.EventIn(id="Acme-Gala-2027", name="Acme Gala"))
    out = tracker.apply(
        "acme-gala-2027", source="Email from venue (Jane), 2 Dec",
        summary="Venue confirmed the ballroom for 120.",
        plan=[{"area": "Venue", "field": "room", "value": "Ballroom", "status": "locked"},
              {"area": "Catering", "field": "menu", "value": "Buffet", "status": "locked"}],
        open_new=[{"what": "Venue owes the floor plan", "who_owes": "Jane",
                   "due_date": "2026-12-09"}],
        agent_id="event_producer", task_id="tsk_1")
    assert len(out["applied"]) == 3 and out["event_id"] == "acme-gala-2027"

    snap = tracker.snapshot("acme-gala-2027")
    assert {(p["area"], p["field"], p["value"]) for p in snap["plan"]} == {
        ("Venue", "room", "Ballroom"), ("Catering", "menu", "Buffet")}
    assert snap["open_items"][0]["who_owes"] == "Jane"
    [change] = snap["changes"]
    assert change["source"].startswith("Email from venue") and change["task_id"] == "tsk_1"
    with session() as s:
        assert any(e.kind == "tracker_updated" for e in s.exec(select(AuditEntry)).all())

    # same field, different case: updates the line instead of adding a second one
    item = snap["open_items"][0]["id"]
    tracker.apply("acme-gala-2027", source="Email from Jane",
                  plan=[{"area": "venue", "field": "ROOM", "value": "Ballroom",
                         "status": "locked"}],
                  open_update=[{"id": item, "status": "done"}])
    snap = tracker.snapshot("acme-gala-2027")
    assert len(snap["plan"]) == 2 and snap["open_items"][0]["status"] == "done"
    assert len(snap["changes"]) == 2


def test_a_locked_value_only_changes_with_unlock(db):
    from app import tracker

    tracker.create_event(tracker.EventIn(id="gala", name="Gala"))
    tracker.apply("gala", source="contract", plan=[
        {"area": "Venue", "field": "room", "value": "Ballroom", "status": "locked"}])
    with pytest.raises(tracker.TrackerError, match="locked"):
        tracker.apply("gala", source="email", plan=[
            {"area": "Venue", "field": "room", "value": "Terrace", "status": "estimate"}])
    out = tracker.apply("gala", source="email", summary="Ballroom flooded.", plan=[
        {"area": "Venue", "field": "room", "value": "Terrace", "status": "estimate",
         "unlock": True}])
    assert out["applied"] == ["Venue / room: Ballroom → Terrace",
                              "Venue / room: locked → estimate"]


def test_costs_are_kept_unless_given_and_added_up_in_code(db):
    from app import tracker

    tracker.create_event(tracker.EventIn(id="gala", name="Gala", currency="SGD"))
    tracker.apply("gala", source="Quote from AV Co", plan=[
        {"area": "AV", "field": "screen", "value": "4m LED", "status": "estimate",
         "supplier_cost": 1200, "client_cost": 1800},
        {"area": "Venue", "field": "room", "value": "Ballroom", "status": "locked",
         "supplier_cost": 5000.555}])
    snap = tracker.snapshot("gala")
    by = {p["field"]: p for p in snap["plan"]}
    assert (by["screen"]["supplier_cost"], by["screen"]["client_cost"]) == (1200, 1800)
    assert by["room"]["supplier_cost"] == 5000.56 and by["room"]["client_cost"] is None
    t = snap["totals"]
    assert (t["supplier_cost"], t["client_cost"], t["margin"]) == (6200.56, 1800, -4400.56)
    assert t["missing_client_cost"] == 1 and t["missing_supplier_cost"] == 0
    assert t["currency"] == "SGD" and t["lines_with_costs"] == 2

    # a value change that leaves the costs out (or null) keeps them
    out = tracker.apply("gala", source="email", plan=[
        {"area": "AV", "field": "screen", "value": "5m LED", "status": "estimate",
         "supplier_cost": None}])
    by = {p["field"]: p for p in tracker.snapshot("gala")["plan"]}
    assert (by["screen"]["supplier_cost"], by["screen"]["client_cost"]) == (1200, 1800)
    assert out["applied"] == ["AV / screen: 4m LED → 5m LED"]

    # costs on a locked line change without unlocking its value; clearing is explicit
    out = tracker.apply("gala", source="Venue invoice", plan=[
        {"area": "Venue", "field": "room", "value": "Ballroom", "status": "locked",
         "client_cost": 6500},
        {"area": "AV", "field": "screen", "value": "5m LED", "status": "estimate",
         "clear_costs": ["supplier_cost"]}])
    assert "Venue / room: client cost 6,500.00" in out["applied"]
    assert "AV / screen: supplier cost 1,200.00 → none" in out["applied"]
    t = tracker.snapshot("gala")["totals"]
    assert (t["supplier_cost"], t["client_cost"], t["margin"]) == (5000.56, 8300, 3299.44)
    assert t["margin_pct"] == 39.8

    with pytest.raises(tracker.TrackerError):
        tracker.apply("gala", source="x", plan=[
            {"area": "AV", "field": "screen", "value": "5m", "supplier_cost": -5}])


def test_a_bad_update_writes_nothing(db):
    from app import tracker

    tracker.create_event(tracker.EventIn(id="gala", name="Gala"))
    bad = [
        dict(plan=[]),  # nothing to change
        dict(plan=[{"area": "AV", "field": "screen", "value": "3m"},
                   {"area": "av", "field": "Screen", "value": "4m"}]),  # twice
        dict(plan=[{"area": "AV", "field": "screen", "value": "3m"}],
             open_update=[{"id": "opn_nope", "status": "done"}]),  # unknown item
        dict(plan=[{"area": "AV", "field": "screen", "value": "3m", "status": "maybe"}]),
    ]
    for kwargs in bad:
        with pytest.raises(tracker.TrackerError):
            tracker.apply("gala", source="x", **kwargs)
    with pytest.raises(tracker.TrackerError):
        tracker.apply("no-such-event", source="x", plan=[{"area": "a", "field": "b",
                                                          "value": "c"}])
    snap = tracker.snapshot("gala")
    assert snap["plan"] == [] and snap["changes"] == []


def test_the_digest_finds_overdue_due_today_and_recent_changes(db):
    from app import tracker

    today = date(2026, 12, 2)
    tracker.create_event(tracker.EventIn(id="gala", name="Gala",
                                         event_date=today + timedelta(days=10)))
    tracker.create_event(tracker.EventIn(id="old", name="Old", status="closed"))
    tracker.apply("gala", source="email", open_new=[
        {"what": "Floor plan", "who_owes": "Venue", "due_date": "2026-11-30"},
        {"what": "Menu", "who_owes": "Caterer", "due_date": "2026-12-02"},
        {"what": "Insurance", "who_owes": "Us", "due_date": "2026-12-20"}])
    tracker.apply("old", source="email", open_new=[
        {"what": "Ignored: closed event", "due_date": "2026-11-01"}])

    d = tracker.digest(today)
    assert [i["what"] for i in d["overdue"]] == ["Floor plan"]
    assert [i["what"] for i in d["due_today"]] == ["Menu"]
    assert d["events"] == [{"id": "gala", "name": "Gala", "event_date": "2026-12-12",
                            "days_to_go": 10}]
    assert len(d["changed_last_24h"]) == 1  # the closed event's change is left out


def test_today_is_singapore_time_unless_set(monkeypatch):
    from datetime import UTC, datetime

    from app import tracker

    # 20:00 UTC on 1 Dec is already 2 Dec in Singapore
    monkeypatch.setattr(tracker, "utcnow", lambda: datetime(2026, 12, 1, 20, 0, tzinfo=UTC))
    monkeypatch.delenv("TRACKER_TIMEZONE", raising=False)
    assert tracker.local_today() == date(2026, 12, 2)
    monkeypatch.setenv("TRACKER_TIMEZONE", "UTC")
    assert tracker.local_today() == date(2026, 12, 1)


def test_writing_needs_approval_and_reading_does_not():
    from app.agents.tools import HUB_TOOLS, needs_approval, risk_of

    risk = {t.name: risk_of(t) for t in HUB_TOOLS}
    assert risk["update_tracker"] == "write"
    assert needs_approval(risk["update_tracker"], "approve_writes")
    assert risk["read_tracker"] == risk["tracker_digest"] == "read"


def test_the_update_tool_applies_with_the_run_ids(db):
    from types import SimpleNamespace

    from app import tracker
    from app.agents.tools import update_tracker

    tracker.create_event(tracker.EventIn(id="gala", name="Gala"))
    runtime = SimpleNamespace(state={"agent_id": "event_producer", "task_id": "tsk_9"})
    out = asyncio.run(update_tracker.coroutine(
        "gala", "Email", "Screen is too small", runtime,
        plan=[tracker.PlanChange(area="AV", field="screen", value="too small: need 4m",
                                 status="open")],
        new_open_items=[{"what": "Find a 4m screen", "who_owes": "Us"}]))
    assert out["event_id"] == "gala", out
    assert tracker.snapshot("gala")["changes"][0]["agent_id"] == "event_producer"
    bad = asyncio.run(update_tracker.coroutine("nope", "Email", "x", runtime,
                                               new_open_items=[{"what": "y"}]))
    assert "error" in bad


def test_routes_hand_edits_are_logged_and_need_the_admin(client, anon):
    ev = _event(client)
    assert ev["id"] == "acme-gala-2027"
    assert client.post("/api/tracker/events", json={"id": "acme-gala-2027",
                                                    "name": "x"}).status_code == 409
    assert client.post("/api/tracker/events", json={"id": "Bad Slug!",
                                                    "name": "x"}).status_code == 422
    r = client.post(f"/api/tracker/events/{ev['id']}/update", json={
        "plan": [{"area": "Venue", "field": "room", "value": "Ballroom", "status": "locked"}]})
    assert r.status_code == 200, r.text
    snap = client.get(f"/api/tracker/events/{ev['id']}").json()
    assert snap["changes"][0]["source"] == "manual"
    r = client.post(f"/api/tracker/events/{ev['id']}/update", json={
        "plan": [{"area": "Venue", "field": "room", "value": "Terrace"}]})
    assert r.status_code == 422 and "locked" in r.json()["detail"]

    item = snap["plan"][0]["id"]
    assert client.delete(f"/api/tracker/events/{ev['id']}/plan/{item}").status_code == 204
    snap = client.get(f"/api/tracker/events/{ev['id']}").json()
    assert snap["plan"] == [] and snap["changes"][0]["summary"] == "Removed Venue / room"
    assert client.get("/api/tracker/events").json()[0]["id"] == ev["id"]
    assert client.get("/api/tracker/events/nope").status_code == 404

    client.post("/api/auth/logout")
    assert anon.post("/api/tracker/events", json={"id": "x-y", "name": "x"}).status_code == 401
    assert anon.post(f"/api/tracker/events/{ev['id']}/update",
                     json={"plan": []}).status_code == 401


@pytest.mark.parametrize("preset", ["event_producer", "vendor_researcher", "daily_reviewer"])
def test_the_event_presets_install(client, preset):
    from app import presets
    from app.agents import registry
    from app.agents.tools import HUB_TOOLS, risk_of

    assert asyncio.run(presets.install(preset)) == (preset, "created")
    agent = registry.get(preset)
    assert set(agent.tools) <= {t.name for t in HUB_TOOLS}
    # only the Producer can write to the tracker
    assert ("update_tracker" in agent.tools) == (preset == "event_producer")
    risk = {t.name: risk_of(t) for t in HUB_TOOLS}
    if preset == "vendor_researcher":
        # researches only; its one write is the hand-off back, which a person approves
        assert [t for t in agent.tools if risk[t] != "read"] == ["hand_off"]
    if preset == "daily_reviewer":
        assert all(risk[t] == "read" for t in agent.tools)


def test_lines_sit_in_standard_areas_and_update_by_id(db):
    from app import tracker

    tracker.create_event(tracker.EventIn(id="gala", name="Gala"))
    tracker.apply("gala", source="Venue quote", plan=[
        {"areas": ["catering", "VENUE"], "field": "package", "value": "Day package with lunch",
         "status": "estimate"},
        {"areas": ["av"], "field": "screen", "value": "4m"}])
    snap = tracker.snapshot("gala")
    pkg = next(p for p in snap["plan"] if p["field"] == "package")
    # tidied and in the standard order, whatever order they were given in
    assert pkg["areas"] == ["Venue", "Catering"] and pkg["area"] == "Venue + Catering"
    assert snap["plan"][0]["field"] == "package"  # Venue sorts before AV
    assert snap["areas"][0] == "Venue" and pkg["standard"]

    # by id: only what's given changes, and it can move to other areas
    out = tracker.apply("gala", source="email", plan=[
        {"id": pkg["id"], "value": "Day package, lunch and coffee breaks"},
        {"id": next(p["id"] for p in snap["plan"] if p["field"] == "screen"),
         "areas": ["AV", "Décor & branding"]}])
    assert "Venue + Catering / package: Day package with lunch → Day package, lunch and " \
           "coffee breaks" in out["applied"]
    assert "AV / screen → AV + Décor & branding / screen" in out["applied"]
    by = {p["field"]: p for p in tracker.snapshot("gala")["plan"]}
    assert by["package"]["status"] == "estimate"  # kept
    assert by["screen"]["areas"] == ["AV", "Décor & branding"]

    with pytest.raises(tracker.TrackerError, match="Use the standard areas") as e:
        tracker.apply("gala", source="x", plan=[{"areas": ["Guests"], "field": "headcount",
                                                  "value": "120"}])
    assert "event section" in str(e.value)
    with pytest.raises(tracker.TrackerError, match="No plan line"):
        tracker.apply("gala", source="x", plan=[{"id": "pln_nope", "value": "x"}])
    with pytest.raises(tracker.TrackerError, match="needs areas and a field"):
        tracker.apply("gala", source="x", plan=[{"field": "menu", "value": "x"}])


def test_guests_and_billing_live_on_the_event(db):
    from app import tracker

    tracker.create_event(tracker.EventIn(id="gala", name="Gala"))
    out = tracker.apply("gala", source="Email from client", event={
        "headcount": 120, "headcount_status": "confirmed", "dietary": "8 veg, 3 halal",
        "add_quote_numbers": ["Q-0045"], "client_po": "PO-77",
        "proof_links": [{"url": "https://mail.google.com/mail/u/0/#inbox/abc",
                         "note": "Client's confirmation"}]})
    assert "Event / headcount: 120" in out["applied"]
    assert "Event / quote numbers: + Q-0045" in out["applied"]
    snap = tracker.snapshot("gala")
    ev = snap["event"]
    assert (ev["headcount"], ev["headcount_status"], ev["client_po"]) == (120, "confirmed",
                                                                         "PO-77")
    assert snap["proof"][0]["kind"] == "link" and snap["proof"][0]["note"]

    # a confirmed headcount needs unlock; numbers are added, never replaced
    with pytest.raises(tracker.TrackerError, match="confirmed"):
        tracker.apply("gala", source="x", event={"headcount": 150})
    out = tracker.apply("gala", source="email", event={
        "headcount": 150, "unlock": True, "add_quote_numbers": ["q-0045", "Q-0051"],
        "add_invoice_numbers": ["INV-0123"]})
    assert "Event / headcount: 120 → 150" in out["applied"]
    ev = tracker.snapshot("gala")["event"]
    assert ev["quote_numbers"] == ["Q-0045", "Q-0051"] and ev["invoice_numbers"] == ["INV-0123"]

    with pytest.raises(tracker.TrackerError):
        tracker.apply("gala", source="x", event={"guest_list_url": "javascript:alert(1)"})

    # a person's edit on the Events page is logged too
    tracker.update_event("gala", tracker.EventIn(id="gala", name="Gala", headcount=160,
                                                 headcount_status="confirmed"))
    assert tracker.snapshot("gala")["changes"][0]["fields"] == ["Event / headcount: 150 → 160"]


def test_old_guests_and_finance_lines_move_onto_the_event(db):
    import importlib.util
    from pathlib import Path

    from sqlalchemy import text

    from app import tracker
    from app.db import get_engine

    path = Path(__file__).resolve().parents[1] / "migrations/versions/0020_areas_guests_proof.py"
    spec = importlib.util.spec_from_file_location("m0020", path)
    mig = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mig)

    tracker.create_event(tracker.EventIn(id="gala", name="Gala"))
    rows = [("Guests", "headcount", "120 pax", "locked"), ("Guests", "Dietary", "8 veg", "open"),
            ("Guests", "VIPs", "CEO + 2", "open"), ("Finance", "client quote", "Q-0045", "open"),
            ("Finance", "PO number", "PO-9", "open"), ("Finance", "deposit", "50%", "open"),
            ("av", "screen", "4m", "open")]
    with get_engine().begin() as conn:
        for i, (a, f, v, s) in enumerate(rows):
            conn.execute(text(
                "insert into plan_item (id, event_id, areas, area, field, value, status, "
                "last_source, updated_at) values (:id, 'gala', '[]', :a, :f, :v, :s, '', "
                "CURRENT_TIMESTAMP)"), dict(id=f"pln_{i}", a=a, f=f, v=v, s=s))
        report = mig.move_legacy(conn)
    assert report and report[0].startswith("gala: Moved onto the event")

    snap = tracker.snapshot("gala")
    ev = snap["event"]
    assert (ev["headcount"], ev["headcount_status"]) == (120, "confirmed")
    assert ev["dietary"] == "8 veg" and ev["guest_notes"] == "VIPs: CEO + 2"
    assert ev["quote_numbers"] == ["Q-0045"] and ev["client_po"] == "PO-9"
    assert {(p["area"], p["field"]) for p in snap["plan"]} == {("Other", "deposit"),
                                                               ("AV", "screen")}
    assert snap["changes"][0]["source"] == "upgrade"


def test_tiles_get_their_numbers_and_events_their_client_pool_and_end_date(db):
    from app import tracker

    tracker.create_event(tracker.EventIn(
        id="gala", name="Gala", client="Equinix", client_id="cl_1", pool_id="pool_9",
        pool_name="FY27 MDF", event_date="2027-03-14", end_date="2027-03-15"))
    tracker.apply("gala", source="Quote", plan=[
        {"area": "AV", "field": "screen", "value": "4m", "status": "locked",
         "supplier_cost": 1000, "client_cost": 1500},
        {"area": "Venue", "field": "room", "value": "Ballroom", "status": "estimate"}],
        open_new=[{"what": "Floor plan", "due_date": "2027-01-01"}])
    [tile] = tracker.list_events(today=date(2027, 2, 1))
    assert (tile["client_id"], tile["pool_name"], tile["end_date"]) == (
        "cl_1", "FY27 MDF", "2027-03-15")
    assert (tile["lines"], tile["locked"], tile["locked_without_proof"]) == (2, 1, 1)
    assert tile["totals"]["margin"] == 500 and (tile["open_items"], tile["overdue"]) == (1, 1)

    with pytest.raises(tracker.TrackerError, match="before the event date"):
        tracker.update_event("gala", tracker.EventIn(id="gala", name="Gala",
                                                     end_date="2027-03-01"))
    with pytest.raises(tracker.TrackerError, match="event date before"):
        tracker.create_event(tracker.EventIn(id="xy", name="X", end_date="2027-03-01"))
    out = tracker.update_event("gala", tracker.EventIn(id="gala", name="Gala",
                                                       pool_name="FY27 MDF – APAC"))
    assert out["pool_name"] == "FY27 MDF – APAC"
    assert "Event / funding" in tracker.snapshot("gala")["changes"][0]["summary"]


def test_the_calendar_shows_event_days_and_due_dates_in_range(db, client):
    from app import tracker

    tracker.create_event(tracker.EventIn(id="gala", name="Gala", event_date="2027-03-14",
                                         end_date="2027-03-16"))
    tracker.create_event(tracker.EventIn(id="later", name="Later", event_date="2027-06-01"))
    tracker.create_event(tracker.EventIn(id="undated", name="Undated"))
    tracker.apply("gala", source="x", open_new=[
        {"what": "Floor plan", "due_date": "2027-03-01"},
        {"what": "Old", "due_date": "2027-01-01"}])
    cal = tracker.calendar(date(2027, 3, 15), date(2027, 3, 31), today=date(2027, 3, 20))
    assert [e["id"] for e in cal["events"]] == ["gala"]  # still running on the 15th
    assert cal["events"][0]["end_date"] == "2027-03-16"
    assert cal["due"] == []
    cal = tracker.calendar(date(2027, 2, 1), date(2027, 3, 31), today=date(2027, 3, 20))
    assert [d["what"] for d in cal["due"]] == ["Floor plan"] and cal["due"][0]["overdue"]
    assert cal["due"][0]["event_name"] == "Gala"
    with pytest.raises(tracker.TrackerError):
        tracker.calendar(date(2027, 3, 1), date(2027, 2, 1))
    with pytest.raises(tracker.TrackerError):
        tracker.calendar(date(2027, 1, 1), date(2029, 1, 1))

    r = client.get("/api/tracker/calendar?from=2027-06-01&to=2027-06-30")
    assert r.status_code == 200 and [e["id"] for e in r.json()["events"]] == ["later"]
    assert client.get("/api/tracker/calendar?from=2027-06-30&to=2027-06-01").status_code == 422
