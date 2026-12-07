"""event tracker: several standard areas per plan line, guests and billing on the event, proof

Plan lines get `areas` (a list); `area` stays as the areas joined ("Venue + Catering"), the
line's key with its field. Old "Guests" and "Finance" lines move onto the event (headcount,
dietary, quote and invoice numbers...); what can't be placed is kept, in the guest notes or
under "Other", so nothing is lost. Each moved event gets a change-log row saying what moved.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-07 10:00:00
"""
import json
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0020'
down_revision: str | None = '0019'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), 'postgresql')
TEXT = sqlmodel.sql.sqltypes.AutoString()


def upgrade() -> None:
    for name, kind, default in [
            ('headcount', sa.Integer(), None), ('headcount_status', TEXT, 'estimate'),
            ('dietary', sa.Text(), ''), ('guest_list_url', TEXT, ''),
            ('guest_notes', sa.Text(), ''), ('client_po', TEXT, ''),
            ('quote_numbers', JSON, '[]'), ('invoice_numbers', JSON, '[]'),
            ('payment_terms', TEXT, '')]:
        op.add_column('tracker_event', sa.Column(name, kind, nullable=default is None,
                                                 server_default=default))
    op.add_column('plan_item', sa.Column('areas', JSON, nullable=False, server_default='[]'))
    op.create_table(
        'tracker_proof',
        sa.Column('id', TEXT, nullable=False),
        sa.Column('event_id', TEXT, nullable=False),
        sa.Column('plan_item_id', TEXT, nullable=True),
        sa.Column('kind', TEXT, nullable=False),
        sa.Column('filename', TEXT, nullable=False),
        sa.Column('mime', TEXT, nullable=False),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('url', TEXT, nullable=False),
        sa.Column('note', TEXT, nullable=False),
        sa.Column('added_by', TEXT, nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'))
    op.create_index('ix_tracker_proof_event_id', 'tracker_proof', ['event_id'])
    op.create_index('ix_tracker_proof_plan_item_id', 'tracker_proof', ['plan_item_id'])
    for line in move_legacy(op.get_bind()):
        print(line)


def downgrade() -> None:
    op.drop_index('ix_tracker_proof_plan_item_id', table_name='tracker_proof')
    op.drop_index('ix_tracker_proof_event_id', table_name='tracker_proof')
    op.drop_table('tracker_proof')
    op.drop_column('plan_item', 'areas')
    for name in ('payment_terms', 'invoice_numbers', 'quote_numbers', 'client_po',
                 'guest_notes', 'guest_list_url', 'dietary', 'headcount_status', 'headcount'):
        op.drop_column('tracker_event', name)


# --- moving old lines (also run by hand on a laptop's SQLite, and by the tests) ----------------

_NUMBER = re.compile(r"^\D{0,3}?(\d[\d,]*)\s*(pax|guests|people|persons|attendees)?\s*$", re.I)


def _fold(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower().replace("é", "e"))


# the standard areas as of this revision (app/tracker.py AREAS), to tidy old names' case
_STANDARD = {_fold(a): a for a in (
    "Venue", "Catering", "AV", "Transport", "Activities", "Décor & branding",
    "Gifts & merchandise", "Talent & entertainment", "Event coordination & management",
    "On-site support", "Other")}


def _json(v):
    return json.loads(v) if isinstance(v, str) else (v or [])


def _plan(area: str, field: str, value: str, status: str) -> tuple[str, str] | None:
    """Where an old Guests or Finance line goes: (event column, text), or None to keep it."""
    a, f = _fold(area), _fold(field)
    if a == "guests":
        if any(w in f for w in ("headcount", "pax", "guests", "attendees", "numberof")):
            m = _NUMBER.match(value.strip())
            if m:
                return "headcount", m.group(1).replace(",", "")
        if "diet" in f:
            return "dietary", value
        if ("list" in f or "rsvp" in f) and re.match(r"^https?://\S+$", value.strip()):
            return "guest_list_url", value.strip()
        return "guest_notes", f"{field}: {value}"
    if a == "finance":
        if "quote" in f:
            return "quote_numbers", value
        if "invoice" in f:
            return "invoice_numbers", value
        if f in ("po", "ponumber", "clientpo") or "purchaseorder" in f:
            return "client_po", value
        if "terms" in f:
            return "payment_terms", value
    return None


def move_legacy(conn) -> list[str]:
    """Fill `areas` for every line, and move old Guests and Finance lines onto their event.
    Returns what it did, one line per event."""
    meta = sa.MetaData()
    plan = sa.Table('plan_item', meta, autoload_with=conn)
    events = sa.Table('tracker_event', meta, autoload_with=conn)
    changes = sa.Table('tracker_change', meta, autoload_with=conn)
    report: list[str] = []
    rows = conn.execute(sa.select(plan)).mappings().all()
    moved: dict[str, list[str]] = {}
    sets: dict[str, dict] = {}
    for r in rows:
        if _json(r['areas']):
            continue  # already done
        target = _plan(r['area'], r['field'], r['value'] or '', r['status'])
        if target is None:
            area = 'Other' if _fold(r['area']) in ('guests', 'finance') else \
                _STANDARD.get(_fold(r['area']), r['area'])
            conn.execute(plan.update().where(plan.c.id == r['id'])
                         .values(areas=[area], area=area))
            continue
        ev = sets.setdefault(r['event_id'], {})
        col, text = target
        if col == 'headcount':
            ev['headcount'] = int(text)
            ev['headcount_status'] = 'confirmed' if r['status'] == 'locked' else 'estimate'
        elif col in ('quote_numbers', 'invoice_numbers'):
            ev.setdefault(col, []).extend(x.strip() for x in re.split(r"[,;]", text)
                                          if x.strip())
        else:
            ev[col] = f"{ev[col]}\n{text}" if ev.get(col) else text
        moved.setdefault(r['event_id'], []).append(f"{r['area']} / {r['field']}")
        conn.execute(plan.delete().where(plan.c.id == r['id']))
    now = datetime.now(UTC)
    for event_id, values in sets.items():
        cur = conn.execute(sa.select(events).where(events.c.id == event_id)).mappings().first()
        if cur is None:
            continue
        for col in ('quote_numbers', 'invoice_numbers'):
            if col in values:
                values[col] = list(dict.fromkeys([*_json(cur[col]), *values[col]]))
        for col in ('dietary', 'guest_notes', 'client_po', 'payment_terms'):
            if col in values and cur[col]:
                values[col] = f"{cur[col]}\n{values[col]}"
        conn.execute(events.update().where(events.c.id == event_id).values(**values))
        text = "Moved onto the event: " + ", ".join(moved[event_id])
        conn.execute(changes.insert().values(
            id=f"chg_{uuid.uuid4().hex[:16]}", at=now, event_id=event_id,
            source="upgrade", summary=text, fields=moved[event_id], decision=""))
        report.append(f"{event_id}: {text}")
    return report
