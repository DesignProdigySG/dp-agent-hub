"""Email channels: the board's Email panel, and connecting the hub's Gmail mailbox."""

import asyncio
import html
import secrets
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select

from app import email_intake, gmail
from app.agents import registry
from app.db import EmailChannel, EmailMessage, audit, session
from app.events.schema import utcnow
from app.security import require_admin, require_viewer
from app.settings_store import get_store

viewer = APIRouter(dependencies=[Depends(require_viewer)])
admin = APIRouter(dependencies=[Depends(require_admin)])

STATE_SECONDS = 600
_states: dict[str, float] = {}  # sign-in state -> expiry (one use each)


def _channel(db, channel_id: str) -> EmailChannel:
    ch = db.get(EmailChannel, channel_id)
    if ch is None:
        raise HTTPException(404, "channel not found")
    return ch


def _check(body: email_intake.ChannelIn) -> email_intake.ChannelIn:
    address = body.address.strip().lower()
    if address.count("@") != 1 or any(c in address for c in " <>,;\r\n"):
        raise HTTPException(422, "Use one email address, e.g. events@dp.sg")
    if registry.get(body.agent_id) is None:
        raise HTTPException(422, f"unknown agent {body.agent_id!r}")
    return body.model_copy(update={"address": address, "name": body.name.strip()})


@viewer.get("/email")
def status() -> dict[str, Any]:
    """The mailbox, the channels and what happened to recent email."""
    m = email_intake.mailbox()
    with session() as db:
        channels = list(db.exec(select(EmailChannel).order_by(EmailChannel.priority,
                                                              EmailChannel.created_at)))
        recent = list(db.exec(select(EmailMessage)
                              .order_by(col(EmailMessage.created_at).desc()).limit(40)))
    return {
        "configured": gmail.configured(), "connected": gmail.connected(),
        "address": m.address, "last_checked_at": m.last_checked_at, "last_error": m.last_error,
        "redirect_uri": gmail.redirect_uri(),
        "channels": [email_intake.out(c) for c in channels],
        "recent": [r.model_dump(mode="json", exclude={"attachments"})
                   | {"attachments": len(r.attachments)} for r in recent],
    }


@admin.post("/email/channels", status_code=201)
def create_channel(body: email_intake.ChannelIn) -> dict[str, Any]:
    body = _check(body)
    ch = EmailChannel(**body.model_dump())
    with session() as db:
        db.add(ch)
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409, f"{body.address} is already a channel") from None
        db.refresh(ch)
    audit("email_channel_created", f"{ch.name} ({ch.address})", agent_id=ch.agent_id,
          data={"channel_id": ch.id})
    return email_intake.out(ch)


@admin.put("/email/channels/{channel_id}")
def update_channel(channel_id: str, body: email_intake.ChannelIn) -> dict[str, Any]:
    body = _check(body)
    with session() as db:
        ch = _channel(db, channel_id)
        for k, v in body.model_dump().items():
            setattr(ch, k, v)
        ch.updated_at = utcnow()
        db.add(ch)
        try:
            db.commit()
        except IntegrityError:
            raise HTTPException(409, f"{body.address} is already a channel") from None
        db.refresh(ch)
    audit("email_channel_updated", f"{ch.name} ({ch.address})", agent_id=ch.agent_id,
          data={"channel_id": ch.id})
    return email_intake.out(ch)


@admin.delete("/email/channels/{channel_id}", status_code=204)
def delete_channel(channel_id: str) -> None:
    """Stops new email on this address; threads already started keep their history."""
    with session() as db:
        ch = _channel(db, channel_id)
        db.delete(ch)
        db.commit()
    audit("email_channel_deleted", f"{ch.name} ({ch.address})", data={"channel_id": ch.id})


@admin.post("/email/check")
async def check_now(request: Request) -> dict[str, Any]:
    result = await request.app.state.hub.check_email()
    return {k: v for k, v in result.items() if k != "tasks"} | {
        "tasks": [t.id for t in result.get("tasks", [])]}


@admin.post("/email/connect")
def connect() -> dict[str, str]:
    """Where to send the browser to sign in to Google as the hub's mailbox."""
    if not gmail.configured():
        raise HTTPException(409, "Add the Google OAuth client ID and secret in Settings > "
                                 "Email channels first.")
    now = time.time()
    for k in [k for k, exp in _states.items() if exp < now]:
        _states.pop(k, None)
    state = secrets.token_urlsafe(24)
    _states[state] = now + STATE_SECONDS
    return {"url": gmail.auth_url(state)}


def _page(title: str, text: str) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
        "<body style='font-family:system-ui;max-width:32rem;margin:4rem auto;line-height:1.5'>"
        f"<h2>{html.escape(title)}</h2><p>{html.escape(text)}</p>"
        "<p><a href='/'>Back to the hub</a></p>")


@admin.get("/email/oauth/callback", response_class=HTMLResponse)
async def callback(code: str = "", state: str = "", error: str = "") -> HTMLResponse:
    if error:
        return _page("Not connected", f"Google said: {error}. Try Connect Google again.")
    if not state or _states.pop(state, 0) < time.time():
        return _page("Not connected", "That sign-in link has expired. Press Connect Google "
                                      "again.")
    try:
        token = await asyncio.to_thread(gmail.exchange_code, code)
    except gmail.GmailError as e:
        return _page("Not connected", str(e))
    await get_store().update({"gmail_refresh_token": token}, actor="google")
    try:
        with gmail.Gmail() as gm:
            address = (await asyncio.to_thread(gm.profile)).get("emailAddress", "")
    except gmail.GmailError as e:
        return _page("Connected, but the mailbox didn't answer", str(e))
    email_intake.reset_mailbox(address)
    audit("email_connected", f"Mailbox {address}")
    return _page("Connected", f"The hub now reads {address}. It checks for new email every "
                              "few minutes; only email sent to a channel becomes a task.")


@admin.post("/email/disconnect")
async def disconnect() -> dict[str, bool]:
    await get_store().update({"gmail_refresh_token": None}, actor="admin")
    email_intake.reset_mailbox()
    audit("email_disconnected", "Mailbox disconnected")
    return {"connected": False}
