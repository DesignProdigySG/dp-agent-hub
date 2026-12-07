import { useEffect, useState } from 'react'

import { Dialog, fieldClass } from '../../components/Dialog'
import { Button, Icon, formatWhen } from '../../components/ui'
import {
  api,
  type OpenItem,
  type PlanItem,
  type PlanStatus,
  type PlanTotals,
  type TrackerEvent,
  type TrackerEventIn,
  type TrackerUpdate,
} from '../../lib/api'
import { useHub } from '../../store/hub'
import { useTracker } from '../../store/tracker'

const label = 'mb-1.5 block text-xs font-medium text-on-surface-variant'
const th = 'px-3 py-2 text-left text-xs font-medium text-on-surface-variant'
const td = 'px-3 py-2 align-top'

const PLAN_TONE: Record<PlanStatus, string> = {
  locked: 'bg-primary-container text-on-primary-container',
  estimate: 'bg-warning/20 text-on-surface',
  open: 'bg-surface-container-highest text-on-surface-variant',
}

/** Amounts as the hub stores them: two decimals, thousands separated. */
function money(v: number | null | undefined) {
  return v == null ? '' : v.toLocaleString('en-SG', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** '' → no amount; otherwise a non-negative number with at most two decimals. */
function parseMoney(s: string): number | null | 'bad' {
  const t = s.replace(/[,\s]/g, '')
  if (!t) return null
  return /^\d+(\.\d{1,2})?$/.test(t) ? Number(t) : 'bad'
}

function daysToGo(date: string | null) {
  if (!date) return ''
  const days = Math.round((new Date(date + 'T00:00:00').getTime() - new Date().setHours(0, 0, 0, 0)) / 86_400_000)
  return days === 0 ? 'today' : days > 0 ? `in ${days} day${days === 1 ? '' : 's'}` : `${-days} days ago`
}

/** Hand edits go through the same update as the agent's, so they're logged and checked. */
async function edit(eventId: string, body: TrackerUpdate) {
  await api.updateTracker(eventId, { summary: '', ...body })
  await useTracker.getState().select(eventId)
}

function EventForm({ ev, onClose }: { ev?: TrackerEvent; onClose: () => void }) {
  const [form, setForm] = useState<TrackerEventIn>({
    id: ev?.id ?? '',
    name: ev?.name ?? '',
    client: ev?.client ?? '',
    event_date: ev?.event_date ?? null,
    status: ev?.status ?? 'active',
    notes: ev?.notes ?? '',
    currency: ev?.currency ?? 'SGD',
  })
  const [error, setError] = useState('')
  const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60)
  const save = async () => {
    setError('')
    try {
      const saved = ev ? await api.updateTrackerEvent(ev.id, form) : await api.createTrackerEvent(form)
      await useTracker.getState().load()
      await useTracker.getState().select(saved.id)
      onClose()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <Dialog title={ev ? `Edit: ${ev.name}` : 'New event'} onClose={onClose}>
      <div className="space-y-4">
        <div>
          <label className={label}>Event name</label>
          <input
            className={fieldClass}
            value={form.name}
            placeholder="e.g. Acme Annual Gala 2027"
            onChange={(e) => setForm({ ...form, name: e.target.value, ...(ev ? {} : { id: slug(e.target.value) }) })}
          />
        </div>
        {!ev && (
          <div>
            <label className={label}>Short id (the agents use it to name the event)</label>
            <input className={fieldClass} value={form.id} onChange={(e) => setForm({ ...form, id: slug(e.target.value) })} />
          </div>
        )}
        <div className="flex flex-wrap gap-4">
          <div className="min-w-48 flex-1">
            <label className={label}>Client</label>
            <input className={fieldClass} value={form.client} onChange={(e) => setForm({ ...form, client: e.target.value })} />
          </div>
          <div>
            <label className={label}>Event date</label>
            <input type="date" className={fieldClass} value={form.event_date ?? ''} onChange={(e) => setForm({ ...form, event_date: e.target.value || null })} />
          </div>
          <div className="w-24">
            <label className={label}>Currency</label>
            <input
              className={fieldClass}
              value={form.currency}
              maxLength={3}
              title="What the plan's supplier and client costs are in"
              onChange={(e) => setForm({ ...form, currency: e.target.value.toUpperCase().replace(/[^A-Z]/g, '') })}
            />
          </div>
        </div>
        <div>
          <label className={label}>Notes</label>
          <textarea rows={3} className={fieldClass} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
        </div>
        {ev && (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.status === 'closed'} onChange={(e) => setForm({ ...form, status: e.target.checked ? 'closed' : 'active' })} />
            Closed (left out of the daily digest)
          </label>
        )}
        {error && <p className="text-sm text-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="text" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} disabled={!form.name.trim() || form.id.length < 2 || form.currency.length !== 3}>
            {ev ? 'Save' : 'Create'}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

function PlanForm({ eventId, item, currency, onClose }: { eventId: string; item?: PlanItem; currency: string; onClose: () => void }) {
  const [form, setForm] = useState({ area: item?.area ?? '', field: item?.field ?? '', value: item?.value ?? '', status: item?.status ?? ('open' as PlanStatus) })
  const [costs, setCosts] = useState({ supplier_cost: money(item?.supplier_cost), client_cost: money(item?.client_cost) })
  const [unlock, setUnlock] = useState(false)
  const [error, setError] = useState('')
  const locked = item?.status === 'locked'
  const parsed = { supplier_cost: parseMoney(costs.supplier_cost), client_cost: parseMoney(costs.client_cost) }
  const badCost = parsed.supplier_cost === 'bad' || parsed.client_cost === 'bad'
  const save = async () => {
    setError('')
    // an emptied cost is cleared explicitly; an empty one that was never set is left alone
    const clear = (['supplier_cost', 'client_cost'] as const).filter((k) => parsed[k] === null && item?.[k] != null)
    try {
      await edit(eventId, {
        plan: [
          {
            ...form,
            unlock,
            supplier_cost: parsed.supplier_cost === 'bad' ? null : parsed.supplier_cost,
            client_cost: parsed.client_cost === 'bad' ? null : parsed.client_cost,
            clear_costs: clear,
          },
        ],
      })
      onClose()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <Dialog title={item ? `${item.area} / ${item.field}` : 'Add to the plan'} onClose={onClose}>
      <div className="space-y-4">
        {!item && (
          <div className="flex gap-3">
            <div className="flex-1">
              <label className={label}>Area</label>
              <input className={fieldClass} value={form.area} placeholder="e.g. AV" onChange={(e) => setForm({ ...form, area: e.target.value })} />
            </div>
            <div className="flex-1">
              <label className={label}>Field</label>
              <input className={fieldClass} value={form.field} placeholder="e.g. screen size" onChange={(e) => setForm({ ...form, field: e.target.value })} />
            </div>
          </div>
        )}
        <div>
          <label className={label}>Value</label>
          <textarea rows={2} className={fieldClass} value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} />
        </div>
        <div>
          <label className={label}>Status</label>
          <select className={fieldClass} value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value as PlanStatus })}>
            <option value="locked">Locked (confirmed in writing)</option>
            <option value="estimate">Estimate (provisional)</option>
            <option value="open">Open (still to decide)</option>
          </select>
        </div>
        <div className="flex gap-3">
          <div className="flex-1">
            <label className={label}>Supplier cost ({currency}, excl. GST)</label>
            <input
              className={`${fieldClass} tabular-nums`}
              inputMode="decimal"
              value={costs.supplier_cost}
              placeholder="What we pay"
              onChange={(e) => setCosts({ ...costs, supplier_cost: e.target.value })}
            />
          </div>
          <div className="flex-1">
            <label className={label}>Client cost ({currency}, excl. GST)</label>
            <input
              className={`${fieldClass} tabular-nums`}
              inputMode="decimal"
              value={costs.client_cost}
              placeholder="What we charge"
              onChange={(e) => setCosts({ ...costs, client_cost: e.target.value })}
            />
          </div>
        </div>
        {badCost && <p className="text-sm text-error">Costs are plain amounts, e.g. 1200 or 1,200.50.</p>}
        {locked && (
          <label className="flex items-center gap-2 rounded-xl bg-error-container px-3 py-2 text-sm text-on-surface">
            <input type="checkbox" checked={unlock} onChange={(e) => setUnlock(e.target.checked)} />
            This value is locked. Tick to change it anyway.
          </label>
        )}
        {error && <p className="text-sm text-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="text" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} disabled={!form.area.trim() || !form.field.trim() || (locked && !unlock) || badCost}>
            Save
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

function OpenItemForm({ eventId, onClose }: { eventId: string; onClose: () => void }) {
  const [form, setForm] = useState({ what: '', who_owes: '', due_date: null as string | null })
  const [error, setError] = useState('')
  const save = async () => {
    try {
      await edit(eventId, { new_open_items: [form] })
      onClose()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <Dialog title="Add an open item" onClose={onClose}>
      <div className="space-y-4">
        <div>
          <label className={label}>What we're waiting for</label>
          <input className={fieldClass} value={form.what} placeholder="e.g. Venue's floor plan" onChange={(e) => setForm({ ...form, what: e.target.value })} />
        </div>
        <div className="flex gap-3">
          <div className="flex-1">
            <label className={label}>Who owes it</label>
            <input className={fieldClass} value={form.who_owes} onChange={(e) => setForm({ ...form, who_owes: e.target.value })} />
          </div>
          <div>
            <label className={label}>Due</label>
            <input type="date" className={fieldClass} value={form.due_date ?? ''} onChange={(e) => setForm({ ...form, due_date: e.target.value || null })} />
          </div>
        </div>
        {error && <p className="text-sm text-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="text" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} disabled={!form.what.trim()}>
            Add
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

function PlanTab({ eventId, plan, totals, isAdmin }: { eventId: string; plan: PlanItem[]; totals: PlanTotals; isAdmin: boolean }) {
  const [editing, setEditing] = useState<PlanItem | 'new' | null>(null)
  const [error, setError] = useState('')
  let lastArea = ''
  return (
    <div className="space-y-2">
      {plan.length ? (
        <table className="w-full text-sm">
          <thead>
            <tr>
              <th className={th}>Area</th>
              <th className={th}>Field</th>
              <th className={th}>Value</th>
              <th className={th}>Status</th>
              <th className={`${th} text-right`}>Supplier cost</th>
              <th className={`${th} text-right`}>Client cost</th>
              <th className={`${th} hidden lg:table-cell`}>Source</th>
              {isAdmin && <th className={th} />}
            </tr>
          </thead>
          <tbody>
            {plan.map((p) => {
              const first = p.area.toLowerCase() !== lastArea
              lastArea = p.area.toLowerCase()
              return (
                <tr key={p.id} className={first ? 'border-t border-outline-variant' : ''}>
                  <td className={`${td} font-medium`}>{first ? p.area : ''}</td>
                  <td className={td}>{p.field}</td>
                  <td className={`${td} whitespace-pre-line`}>{p.value}</td>
                  <td className={td}>
                    <span className={`rounded-full px-2 py-0.5 text-xs ${PLAN_TONE[p.status]}`}>{p.status}</span>
                  </td>
                  <td className={`${td} whitespace-nowrap text-right tabular-nums`}>{money(p.supplier_cost)}</td>
                  <td className={`${td} whitespace-nowrap text-right tabular-nums`}>{money(p.client_cost)}</td>
                  <td className={`${td} hidden text-xs text-on-surface-variant lg:table-cell`}>{p.last_source}</td>
                  {isAdmin && (
                    <td className={`${td} whitespace-nowrap text-right`}>
                      <Button variant="text" className="!h-7 !px-2" title="Edit" onClick={() => setEditing(p)}>
                        <Icon name="edit" />
                      </Button>
                      <Button
                        variant="text"
                        className="!h-7 !px-2"
                        title="Remove this line (logged)"
                        onClick={() =>
                          api
                            .removePlanItem(eventId, p.id)
                            .then(() => useTracker.getState().select(eventId))
                            .catch((e: Error) => setError(e.message))
                        }
                      >
                        <Icon name="delete" />
                      </Button>
                    </td>
                  )}
                </tr>
              )
            })}
          </tbody>
          {totals.lines_with_costs > 0 && (
            <tfoot>
              <tr className="border-t-2 border-outline-variant font-medium">
                <td className={td} colSpan={4}>
                  Total ({totals.currency}, excl. GST)
                </td>
                <td className={`${td} whitespace-nowrap text-right tabular-nums`}>{money(totals.supplier_cost)}</td>
                <td className={`${td} whitespace-nowrap text-right tabular-nums`}>{money(totals.client_cost)}</td>
                <td className={`${td} hidden lg:table-cell`} />
                {isAdmin && <td className={td} />}
              </tr>
            </tfoot>
          )}
        </table>
      ) : (
        <p className="px-3 py-6 text-center text-sm text-on-surface-variant">Nothing in the plan yet. The Event Producer fills it from emails, or add lines yourself.</p>
      )}
      {error && <p className="text-sm text-error">{error}</p>}
      {isAdmin && (
        <Button variant="text" onClick={() => setEditing('new')}>
          <Icon name="add" /> Add to the plan
        </Button>
      )}
      {editing && <PlanForm eventId={eventId} item={editing === 'new' ? undefined : editing} currency={totals.currency} onClose={() => setEditing(null)} />}
    </div>
  )
}

function OpenItemsTab({ eventId, items, isAdmin }: { eventId: string; items: OpenItem[]; isAdmin: boolean }) {
  const [adding, setAdding] = useState(false)
  const [showClosed, setShowClosed] = useState(false)
  const [error, setError] = useState('')
  const act = (body: TrackerUpdate) => () => edit(eventId, body).catch((e: Error) => setError(e.message))
  const shown = items.filter((i) => showClosed || i.status === 'open')
  const closed = items.length - items.filter((i) => i.status === 'open').length
  return (
    <div className="space-y-2">
      {shown.length ? (
        <table className="w-full text-sm">
          <thead>
            <tr>
              <th className={th}>Waiting for</th>
              <th className={th}>Who owes it</th>
              <th className={th}>Due</th>
              <th className={th}>Chased</th>
              {isAdmin && <th className={th} />}
            </tr>
          </thead>
          <tbody>
            {shown.map((i) => (
              <tr key={i.id} className={`border-t border-outline-variant ${i.status !== 'open' ? 'opacity-50' : ''}`}>
                <td className={td}>
                  {i.what}
                  {i.status !== 'open' && <span className="ml-2 text-xs">({i.status})</span>}
                </td>
                <td className={td}>{i.who_owes}</td>
                <td className={`${td} whitespace-nowrap ${i.overdue ? 'font-medium text-error' : ''}`}>
                  {i.due_date ? `${i.due_date}${i.overdue ? ' · overdue' : ''}` : '—'}
                </td>
                <td className={`${td} tabular-nums`}>{i.chase_count || ''}</td>
                {isAdmin && (
                  <td className={`${td} whitespace-nowrap text-right`}>
                    {i.status === 'open' ? (
                      <>
                        <Button variant="text" className="!h-7 !px-2" title="Chased again" onClick={act({ open_item_updates: [{ id: i.id, chased: true }] })}>
                          <Icon name="forward_to_inbox" />
                        </Button>
                        <Button variant="text" className="!h-7 !px-2" title="Done" onClick={act({ open_item_updates: [{ id: i.id, status: 'done' }] })}>
                          <Icon name="check_circle" />
                        </Button>
                        <Button variant="text" className="!h-7 !px-2" title="No longer needed" onClick={act({ open_item_updates: [{ id: i.id, status: 'cancelled' }] })}>
                          <Icon name="block" />
                        </Button>
                      </>
                    ) : (
                      <Button variant="text" className="!h-7 !px-2" title="Reopen" onClick={act({ open_item_updates: [{ id: i.id, status: 'open' }] })}>
                        <Icon name="undo" />
                      </Button>
                    )}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p className="px-3 py-6 text-center text-sm text-on-surface-variant">Not waiting on anything.</p>
      )}
      {error && <p className="text-sm text-error">{error}</p>}
      <div className="flex items-center gap-2">
        {isAdmin && (
          <Button variant="text" onClick={() => setAdding(true)}>
            <Icon name="add" /> Add an open item
          </Button>
        )}
        {closed > 0 && (
          <button className="ml-auto text-xs text-on-surface-variant underline" onClick={() => setShowClosed(!showClosed)}>
            {showClosed ? 'Hide' : 'Show'} {closed} closed
          </button>
        )}
      </div>
      {adding && <OpenItemForm eventId={eventId} onClose={() => setAdding(false)} />}
    </div>
  )
}

function ChangeLogTab() {
  const changes = useTracker((s) => s.snapshot?.changes ?? [])
  const agents = useHub((s) => s.agents)
  if (!changes.length) return <p className="px-3 py-6 text-center text-sm text-on-surface-variant">No changes yet.</p>
  return (
    <ol className="space-y-2">
      {changes.map((c) => {
        const agent = agents.find((a) => a.id === c.agent_id)
        return (
          <li key={c.id} className="rounded-2xl bg-surface px-3 py-2 text-sm">
            <div className="flex flex-wrap items-baseline gap-x-2 text-xs text-on-surface-variant">
              <span>{formatWhen(c.at)}</span>
              <span>· {c.source}</span>
              {agent && <span style={{ color: agent.color }}>· approved from {agent.name}</span>}
            </div>
            <p className="mt-1">{c.summary}</p>
            {c.fields.length > 0 && (
              <ul className="mt-1 list-disc pl-5 text-xs text-on-surface-variant">
                {c.fields.map((f, n) => (
                  <li key={n}>{f}</li>
                ))}
              </ul>
            )}
            {c.decision && <p className="mt-1 text-xs"><b>Decision:</b> {c.decision}</p>}
          </li>
        )
      })}
    </ol>
  )
}

/** The event tracker: each event's plan, what we're waiting on, and what changed. */
export default function EventsView() {
  const { events, loaded, selected, snapshot, error, load, select } = useTracker()
  const isAdmin = useHub((s) => s.auth.authenticated)
  const [tab, setTab] = useState<'plan' | 'open' | 'log'>('plan')
  const [form, setForm] = useState<'new' | 'edit' | null>(null)
  useEffect(() => {
    load()
    const t = setInterval(load, 30_000)
    return () => clearInterval(t)
  }, [load])

  const ev = snapshot?.event
  const open = snapshot?.open_items.filter((i) => i.status === 'open') ?? []
  const overdue = open.filter((i) => i.overdue).length
  const totals = snapshot?.totals
  const missingCosts = totals ? totals.missing_supplier_cost + totals.missing_client_cost : 0

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-y-auto rounded-3xl bg-surface-container p-4">
      <header className="flex flex-wrap items-center gap-2">
        <Icon name="event_note" />
        <h1 className="text-lg font-semibold">Events</h1>
        {events.length > 0 && (
          <select className={`${fieldClass} !w-auto`} value={selected ?? ''} onChange={(e) => select(e.target.value)}>
            {events.map((e) => (
              <option key={e.id} value={e.id}>
                {e.name}
                {e.status === 'closed' ? ' (closed)' : ''}
                {e.overdue ? ` · ${e.overdue} overdue` : ''}
              </option>
            ))}
          </select>
        )}
        {isAdmin && (
          <Button variant="tonal" className="ml-auto" onClick={() => setForm('new')}>
            <Icon name="add" /> New event
          </Button>
        )}
      </header>
      {error && <p className="text-sm text-error">{error}</p>}

      {loaded && !events.length && (
        <div className="mx-auto max-w-lg space-y-2 py-10 text-center text-sm text-on-surface-variant">
          <p className="text-base text-on-surface">No events yet.</p>
          <p>
            Create one for a real job. Then give the <b>Event Producer</b> an email (Board → New task → Process this email): it proposes one update to the plan and
            open items, which you approve, and drafts the replies for you to send.
          </p>
        </div>
      )}

      {ev && snapshot && (
        <>
          <section className="flex flex-wrap items-start gap-x-6 gap-y-1 rounded-2xl bg-surface px-4 py-3">
            <div className="min-w-0 flex-1">
              <div className="flex items-center gap-2">
                <h2 className="truncate text-base font-semibold">{ev.name}</h2>
                {ev.status === 'closed' && <span className="rounded-full bg-surface-container-highest px-2 text-xs">closed</span>}
                {isAdmin && (
                  <Button variant="text" className="!h-7 !px-2" title="Edit event" onClick={() => setForm('edit')}>
                    <Icon name="edit" />
                  </Button>
                )}
              </div>
              <p className="text-sm text-on-surface-variant">
                {[ev.client, ev.event_date && `${ev.event_date} (${daysToGo(ev.event_date)})`, ev.id].filter(Boolean).join(' · ')}
              </p>
              {ev.notes && <p className="mt-1 whitespace-pre-line text-sm">{ev.notes}</p>}
            </div>
            <div className="flex gap-4 text-sm">
              <div>
                <div className="text-xl font-semibold tabular-nums">{open.length}</div>
                <div className="text-xs text-on-surface-variant">open items</div>
              </div>
              <div>
                <div className={`text-xl font-semibold tabular-nums ${overdue ? 'text-error' : ''}`}>{overdue}</div>
                <div className="text-xs text-on-surface-variant">overdue</div>
              </div>
              {totals && totals.lines_with_costs > 0 && (
                <div title={`Client ${money(totals.client_cost)} − supplier ${money(totals.supplier_cost)} ${totals.currency}, excl. GST`}>
                  <div className={`text-xl font-semibold tabular-nums ${totals.margin < 0 ? 'text-error' : ''}`}>
                    {money(totals.margin)}
                    {totals.margin_pct != null && <span className="ml-1 text-sm font-normal text-on-surface-variant">{totals.margin_pct}%</span>}
                  </div>
                  <div className="text-xs text-on-surface-variant">
                    margin ({totals.currency})
                    {missingCosts > 0 && <span className="text-warning"> · {missingCosts} cost{missingCosts === 1 ? '' : 's'} missing</span>}
                  </div>
                </div>
              )}
            </div>
          </section>

          <nav className="flex gap-1" role="tablist">
            {(
              [
                ['plan', 'Plan', snapshot.plan.length],
                ['open', 'Open items', open.length],
                ['log', 'Change log', snapshot.changes.length],
              ] as const
            ).map(([id, name, n]) => (
              <button
                key={id}
                role="tab"
                aria-selected={tab === id}
                onClick={() => setTab(id)}
                className={`rounded-full px-4 py-1.5 text-sm ${tab === id ? 'bg-secondary-container font-medium text-on-secondary-container' : 'text-on-surface-variant hover:bg-surface'}`}
              >
                {name} <span className="tabular-nums opacity-70">{n}</span>
              </button>
            ))}
          </nav>

          <div className="rounded-2xl bg-surface-container-high p-2">
            {tab === 'plan' && <PlanTab eventId={ev.id} plan={snapshot.plan} totals={snapshot.totals} isAdmin={isAdmin} />}
            {tab === 'open' && <OpenItemsTab eventId={ev.id} items={snapshot.open_items} isAdmin={isAdmin} />}
            {tab === 'log' && <ChangeLogTab />}
          </div>
        </>
      )}

      {form && <EventForm ev={form === 'edit' ? ev : undefined} onClose={() => setForm(null)} />}
    </div>
  )
}
