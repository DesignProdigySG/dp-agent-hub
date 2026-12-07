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
              {"area": "Guests", "field": "headcount", "value": "120", "status": "locked"}],
        open_new=[{"what": "Venue owes the floor plan", "who_owes": "Jane",
                   "due_date": "2026-12-09"}],
        agent_id="event_producer", task_id="tsk_1")
    assert len(out["applied"]) == 3 and out["event_id"] == "acme-gala-2027"

    snap = tracker.snapshot("acme-gala-2027")
    assert {(p["area"], p["field"], p["value"]) for p in snap["plan"]} == {
        ("Venue", "room", "Ballroom"), ("Guests", "headcount", "120")}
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
        {"area": "Guests", "field": "headcount", "value": "120", "status": "locked"}])
    with pytest.raises(tracker.TrackerError, match="locked"):
        tracker.apply("gala", source="email", plan=[
            {"area": "Guests", "field": "headcount", "value": "140", "status": "estimate"}])
    out = tracker.apply("gala", source="email", summary="Client added 20 guests.", plan=[
        {"area": "Guests", "field": "headcount", "value": "140", "status": "estimate",
         "unlock": True}])
    assert out["applied"] == ["Guests / headcount: 120 → 140"]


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
