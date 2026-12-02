"""Triggers: the public webhook other apps call, and the admin's routes to manage them."""

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlmodel import select

from app import triggers
from app.agents import registry
from app.db import Trigger, audit, session
from app.events.schema import utcnow
from app.security import client_ip, record_failure, require_admin, require_viewer, throttle

public = APIRouter()
viewer = APIRouter(dependencies=[Depends(require_viewer)])
admin = APIRouter(dependencies=[Depends(require_admin)])


async def _started(request: Request, task) -> None:
    await request.app.state.hub.task_changed(task)


@public.post("/hooks/{trigger_id}", status_code=202)
async def hook(trigger_id: str, request: Request) -> dict[str, Any]:
    """Start the trigger's agent. Send JSON, with the secret in an X-Hub-Secret header."""
    ip = "hook:" + client_ip(request)  # failures counted apart from sign-in failures
    throttle(ip, limit=10)
    if int(request.headers.get("content-length") or 0) > triggers.MAX_BODY:
        raise HTTPException(413, f"Send at most {triggers.MAX_BODY} bytes of JSON")
    raw = await request.body()
    if len(raw) > triggers.MAX_BODY:
        raise HTTPException(413, f"Send at most {triggers.MAX_BODY} bytes of JSON")
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        raise HTTPException(422, "The body must be JSON") from None
    try:
        task, duplicate = triggers.fire(trigger_id, request.headers.get("x-hub-secret"), data,
                                        key=request.headers.get("idempotency-key", ""))
    except triggers.TriggerError as e:
        if e.status == 401:
            record_failure(ip)
        raise HTTPException(e.status, e.message) from None
    if not duplicate:
        await _started(request, task)
    return {"task_id": task.id, "duplicate": duplicate}


def _get(db, trigger_id: str) -> Trigger:
    t = db.get(Trigger, trigger_id)
    if t is None:
        raise HTTPException(404, "trigger not found")
    return t


def _check_agent(agent_id: str) -> None:
    if registry.get(agent_id) is None:
        raise HTTPException(422, f"unknown agent {agent_id!r}")


@viewer.get("/triggers")
def list_triggers() -> list[dict[str, Any]]:
    with session() as db:
        rows = db.exec(select(Trigger).order_by(Trigger.created_at)).all()
    return [triggers.out(t) for t in rows]


@admin.post("/triggers", status_code=201)
def create_trigger(body: triggers.TriggerIn) -> dict[str, Any]:
    """Returns the secret once; only its hash is kept."""
    _check_agent(body.agent_id)
    secret, digest = triggers.new_secret()
    t = Trigger(**body.model_dump(), secret_hash=digest)
    with session() as db:
        db.add(t)
        db.commit()
        db.refresh(t)
    audit("trigger_created", t.title, agent_id=t.agent_id, data={"trigger_id": t.id})
    return {**triggers.out(t), "secret": secret}


@admin.put("/triggers/{trigger_id}")
def update_trigger(trigger_id: str, body: triggers.TriggerIn) -> dict[str, Any]:
    _check_agent(body.agent_id)
    with session() as db:
        t = _get(db, trigger_id)
        for k, v in body.model_dump().items():
            setattr(t, k, v)
        t.updated_at = utcnow()
        db.add(t)
        db.commit()
        db.refresh(t)
    audit("trigger_updated", t.title + ("" if t.enabled else " (paused)"), agent_id=t.agent_id,
          data={"trigger_id": t.id})
    return triggers.out(t)


@admin.post("/triggers/{trigger_id}/secret")
def new_secret(trigger_id: str) -> dict[str, Any]:
    """Replace the secret. The old one stops working at once."""
    secret, digest = triggers.new_secret()
    with session() as db:
        t = _get(db, trigger_id)
        t.secret_hash, t.updated_at = digest, utcnow()
        db.add(t)
        db.commit()
        db.refresh(t)
    audit("trigger_secret_changed", t.title, agent_id=t.agent_id, data={"trigger_id": t.id})
    return {**triggers.out(t), "secret": secret}


@admin.delete("/triggers/{trigger_id}", status_code=204)
def delete_trigger(trigger_id: str) -> None:
    with session() as db:
        t = _get(db, trigger_id)
        db.delete(t)
        db.commit()
    audit("trigger_deleted", t.title, agent_id=t.agent_id, data={"trigger_id": t.id})


@admin.post("/triggers/{trigger_id}/test", status_code=202)
async def test_trigger(trigger_id: str, request: Request) -> dict[str, Any]:
    """Fire it from the hub with sample data (no secret needed: the admin is signed in)."""
    raw = await request.body()
    if len(raw) > triggers.MAX_BODY:
        raise HTTPException(413, f"Send at most {triggers.MAX_BODY} bytes of JSON")
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        raise HTTPException(422, "The sample must be JSON") from None
    try:
        task, _ = triggers.fire(trigger_id, None, data, test=True)
    except triggers.TriggerError as e:
        raise HTTPException(e.status, e.message) from None
    await _started(request, task)
    return {"task_id": task.id, "duplicate": False}
