import { useEffect, useState, type ReactNode } from 'react'

import { Dialog, fieldClass } from '../../components/Dialog'
import { Button, Icon, formatWhen } from '../../components/ui'
import {
  api,
  type BudgetPool,
  type OpenItem,
  type PlanItem,
  type PlanStatus,
  type TrackerEvent,
  type TrackerEventIn,
  type TrackerSnapshot,
  type TrackerUpdate,
} from '../../lib/api'
import { useHub } from '../../store/hub'
import { useTracker } from '../../store/tracker'
import { ClientPicker, PoolPicker, usePools } from './BillingPickers'
import { ClientsLevel } from './ClientsLevel'
import { AreaPicker, Section, daysToGo, eventDates, groupByClient, label, money, parseMoney, roundMoney, td, th } from './common'
import { EventTiles } from './EventTiles'
import { ProofPanel } from './ProofPanel'
import { VendorPanel, VendorPicker, VendorsView } from './VendorsView'

const PLAN_TONE: Record<PlanStatus, string> = {
  locked: 'bg-primary-container text-on-primary-container',
  estimate: 'bg-warning/20 text-on-surface',
  open: 'bg-surface-container-highest text-on-surface-variant',
}

/** Hand edits go through the same update as the agent's, so they're logged and checked. */
async function edit(eventId: string, body: TrackerUpdate) {
  await api.updateTracker(eventId, { summary: '', ...body })
  await useTracker.getState().select(eventId)
}

/** "Q-1, Q-2" ⇄ ['Q-1', 'Q-2'] */
const splitList = (s: string) =>
  s
    .split(/[,;\n]/)
    .map((x) => x.trim())
    .filter(Boolean)

function EventForm({ ev, preset, onClose }: { ev?: TrackerEvent; preset?: { client: string; client_id: string }; onClose: () => void }) {
  const [form, setForm] = useState<TrackerEventIn>({
    id: ev?.id ?? '',
    name: ev?.name ?? '',
    client: ev?.client ?? preset?.client ?? '',
    client_id: ev?.client_id ?? preset?.client_id ?? '',
    pool_id: ev?.pool_id ?? '',
    pool_name: ev?.pool_name ?? '',
    event_date: ev?.event_date ?? null,
    end_date: ev?.end_date ?? null,
    status: ev?.status ?? 'active',
    notes: ev?.notes ?? '',
    currency: ev?.currency ?? 'SGD',
    headcount: ev?.headcount ?? null,
    headcount_status: ev?.headcount_status ?? 'estimate',
    dietary: ev?.dietary ?? '',
    guest_list_url: ev?.guest_list_url ?? '',
    guest_notes: ev?.guest_notes ?? '',
    client_po: ev?.client_po ?? '',
    quote_numbers: ev?.quote_numbers ?? [],
    invoice_numbers: ev?.invoice_numbers ?? [],
    payment_terms: ev?.payment_terms ?? '',
  })
  const [numbers, setNumbers] = useState({ quotes: (ev?.quote_numbers ?? []).join(', '), invoices: (ev?.invoice_numbers ?? []).join(', ') })
  const [error, setError] = useState('')
  const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 60)
  const badUrl = !!form.guest_list_url.trim() && !/^https?:\/\/\S+$/.test(form.guest_list_url.trim())
  const badEnd = !!form.end_date && (!form.event_date || form.end_date < form.event_date)
  const save = async () => {
    setError('')
    const body = { ...form, quote_numbers: splitList(numbers.quotes), invoice_numbers: splitList(numbers.invoices) }
    try {
      const saved = ev ? await api.updateTrackerEvent(ev.id, body) : await api.createTrackerEvent(body)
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
        <ClientPicker
          name={form.client}
          clientId={form.client_id}
          onChange={(client, client_id) =>
            // another client's pool doesn't carry over
            setForm({ ...form, client, client_id, ...(client_id === form.client_id ? {} : { pool_id: '', pool_name: '' }) })
          }
        />
        <div className="flex flex-wrap gap-4">
          <div>
            <label className={label}>Event date</label>
            <input type="date" className={fieldClass} value={form.event_date ?? ''} onChange={(e) => setForm({ ...form, event_date: e.target.value || null })} />
          </div>
          <div>
            <label className={label}>End date (multi-day)</label>
            <input
              type="date"
              className={fieldClass}
              value={form.end_date ?? ''}
              min={form.event_date ?? undefined}
              onChange={(e) => setForm({ ...form, end_date: e.target.value || null })}
            />
            {badEnd && <p className="mt-1 text-xs text-error">{form.event_date ? 'Ends before it starts.' : 'Set the event date first.'}</p>}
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
        <Section title="Guests">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-32">
              <label className={label}>Headcount</label>
              <input
                className={`${fieldClass} tabular-nums`}
                inputMode="numeric"
                value={form.headcount ?? ''}
                placeholder="pax"
                onChange={(e) => {
                  const digits = e.target.value.replace(/\D/g, '').slice(0, 7)
                  setForm({ ...form, headcount: digits ? Number(digits) : null })
                }}
              />
            </div>
            <div className="flex-1">
              <select
                className={fieldClass}
                value={form.headcount_status}
                onChange={(e) => setForm({ ...form, headcount_status: e.target.value as TrackerEventIn['headcount_status'] })}
              >
                <option value="estimate">Estimate</option>
                <option value="confirmed">Confirmed in writing (the agent needs unlock to change it)</option>
              </select>
            </div>
          </div>
          <div>
            <label className={label}>Dietary breakdown</label>
            <input className={fieldClass} value={form.dietary} placeholder="e.g. 8 veg, 3 halal, 1 nut allergy" onChange={(e) => setForm({ ...form, dietary: e.target.value })} />
          </div>
          <div>
            <label className={label}>Guest list / RSVP link</label>
            <input className={fieldClass} value={form.guest_list_url} placeholder="https://…" onChange={(e) => setForm({ ...form, guest_list_url: e.target.value })} />
            {badUrl && <p className="mt-1 text-xs text-error">Use a link starting with https://</p>}
          </div>
          <div>
            <label className={label}>Guest notes</label>
            <textarea rows={2} className={fieldClass} value={form.guest_notes} placeholder="VIPs, accessibility needs, dress code…" onChange={(e) => setForm({ ...form, guest_notes: e.target.value })} />
          </div>
        </Section>
        <Section title="Billing">
          <PoolPicker clientId={form.client_id} poolId={form.pool_id} poolName={form.pool_name} onChange={(pool_id, pool_name) => setForm({ ...form, pool_id, pool_name })} />
          <div className="flex flex-wrap gap-3">
            <div className="min-w-40 flex-1">
              <label className={label}>Client PO (optional reference)</label>
              <input className={fieldClass} value={form.client_po} onChange={(e) => setForm({ ...form, client_po: e.target.value })} />
            </div>
            <div className="min-w-40 flex-1">
              <label className={label}>Payment terms</label>
              <input className={fieldClass} value={form.payment_terms} placeholder="e.g. 50% deposit, balance 30 days" onChange={(e) => setForm({ ...form, payment_terms: e.target.value })} />
            </div>
          </div>
          <div className="flex flex-wrap gap-3">
            <div className="min-w-40 flex-1">
              <label className={label}>DP quote numbers</label>
              <input className={fieldClass} value={numbers.quotes} placeholder="Q-0045, Q-0051" onChange={(e) => setNumbers({ ...numbers, quotes: e.target.value })} />
            </div>
            <div className="min-w-40 flex-1">
              <label className={label}>Client invoice numbers</label>
              <input className={fieldClass} value={numbers.invoices} placeholder="INV-0123" onChange={(e) => setNumbers({ ...numbers, invoices: e.target.value })} />
            </div>
          </div>
          <p className="text-xs text-on-surface-variant">Amounts stay in the invoicing app; these are the references.</p>
        </Section>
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
          <Button onClick={save} disabled={!form.name.trim() || form.id.length < 2 || form.currency.length !== 3 || badUrl || badEnd}>
            {ev ? 'Save' : 'Create'}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

function PlanForm({ eventId, item, currency, areas, onClose }: { eventId: string; item?: PlanItem; currency: string; areas: string[]; onClose: () => void }) {
  const [form, setForm] = useState({ field: item?.field ?? '', value: item?.value ?? '', status: item?.status ?? ('open' as PlanStatus) })
  const [picked, setPicked] = useState<string[]>(item?.areas ?? [])
  const [costs, setCosts] = useState({ supplier_cost: money(item?.supplier_cost), client_cost: money(item?.client_cost) })
  const [vendor, setVendor] = useState(item?.vendor ?? null)
  const [unlock, setUnlock] = useState(false)
  const [error, setError] = useState('')
  const locked = item?.status === 'locked'
  // only the value and status are locked; areas, field and costs can change freely
  const touchesLock = locked && (form.value.trim() !== item?.value || form.status !== 'locked')
  const parsed = { supplier_cost: parseMoney(costs.supplier_cost), client_cost: parseMoney(costs.client_cost) }
  const badCost = parsed.supplier_cost === 'bad' || parsed.client_cost === 'bad'
  const save = async () => {
    setError('')
    // an emptied cost is cleared explicitly; an empty one that was never set is left alone
    const clear = (['supplier_cost', 'client_cost'] as const).filter((k) => parsed[k] === null && item?.[k] != null)
    // only standard areas are sent; an old line left with none keeps its old area
    const std = picked.filter((a) => areas.includes(a))
    const moved = !item || std.join('|') !== item.areas.join('|')
    try {
      await edit(eventId, {
        plan: [
          {
            ...(item ? { id: item.id } : {}),
            ...(moved && std.length ? { areas: std } : {}),
            ...form,
            unlock,
            supplier_cost: parsed.supplier_cost === 'bad' ? null : parsed.supplier_cost,
            client_cost: parsed.client_cost === 'bad' ? null : parsed.client_cost,
            clear_costs: clear,
            // only sent when it changed: '' takes the vendor off
            ...((vendor?.id ?? '') !== (item?.vendor_id ?? '') ? { vendor_id: vendor?.id ?? '' } : {}),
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
        <div>
          <label className={label}>Areas (tick several if one supplier or package covers them)</label>
          <AreaPicker all={areas} value={picked} onChange={setPicked} />
        </div>
        <div>
          <label className={label}>Field</label>
          <input className={fieldClass} value={form.field} placeholder="e.g. screen size, menu, coach hire" onChange={(e) => setForm({ ...form, field: e.target.value })} />
        </div>
        <div>
          <label className={label}>Value</label>
          <textarea rows={2} className={fieldClass} value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} />
        </div>
        <div>
          <label className={label}>Vendor</label>
          <VendorPicker value={vendor} onChange={setVendor} area={picked.find((a) => areas.includes(a))} />
          {vendor?.status === 'avoid' && <p className="mt-1 text-xs text-error">This vendor is marked “avoid” in the vendor database.</p>}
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
            This value is locked. Tick to change its value or status anyway.
          </label>
        )}
        {error && <p className="text-sm text-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="text" onClick={onClose}>
            Cancel
          </Button>
          <Button
            onClick={save}
            disabled={(!item && !picked.some((a) => areas.includes(a))) || (item && !picked.length) || !form.field.trim() || (touchesLock && !unlock) || badCost}
          >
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

function PlanTab({ snapshot, isAdmin }: { snapshot: TrackerSnapshot; isAdmin: boolean }) {
  const { plan, totals, areas } = snapshot
  const eventId = snapshot.event.id
  const [editing, setEditing] = useState<PlanItem | 'new' | null>(null)
  const [proofFor, setProofFor] = useState<string | null>(null)
  const [vendorOpen, setVendorOpen] = useState<string | null>(null)
  const [filter, setFilter] = useState('')
  const [error, setError] = useState('')
  const used = areas.filter((a) => plan.some((p) => p.areas.includes(a)))
  const shown = filter ? plan.filter((p) => p.areas.includes(filter)) : plan
  const proofLine = plan.find((p) => p.id === proofFor)
  const cols = 9 + (isAdmin ? 1 : 0)
  let lastGroup = ''
  return (
    <div className="space-y-2">
      {used.length > 1 && (
        <div className="flex flex-wrap gap-1.5 px-1">
          {['', ...used].map((a) => (
            <button
              key={a || 'all'}
              onClick={() => setFilter(a)}
              className={`rounded-full px-3 py-1 text-xs ${filter === a ? 'bg-secondary-container font-medium text-on-secondary-container' : 'text-on-surface-variant hover:bg-surface'}`}
            >
              {a || 'All'}
            </button>
          ))}
        </div>
      )}
      {shown.length ? (
        <table className="w-full text-sm">
          <thead>
            <tr>
              <th className={th}>Areas</th>
              <th className={th}>Field</th>
              <th className={th}>Value</th>
              <th className={th}>Vendor</th>
              <th className={th}>Status</th>
              <th className={`${th} text-right`}>Supplier cost</th>
              <th className={`${th} text-right`}>Client cost</th>
              <th className={th} title="Proof">
                <Icon name="attach_file" className="!text-base" />
              </th>
              <th className={`${th} hidden lg:table-cell`}>Source</th>
              {isAdmin && <th className={th} />}
            </tr>
          </thead>
          <tbody>
            {shown.map((p) => {
              const group = p.areas[0] ?? p.area
              const first = group !== lastGroup
              lastGroup = group
              const needsProof = p.status === 'locked' && !p.proof.length
              return (
                <tr key={p.id} className={first ? 'border-t border-outline-variant' : ''}>
                  <td className={td}>
                    <div className="flex flex-wrap gap-1">
                      {p.areas.map((a, n) => (
                        <span
                          key={a}
                          className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs ${n === 0 ? 'bg-surface-container-highest font-medium' : 'border border-outline-variant text-on-surface-variant'}`}
                        >
                          {a}
                        </span>
                      ))}
                      {!p.standard && (
                        <span className="text-xs text-warning" title="An old area name: edit the line to pick standard areas">
                          <Icon name="warning" className="!text-sm" />
                        </span>
                      )}
                    </div>
                  </td>
                  <td className={td}>{p.field}</td>
                  <td className={`${td} whitespace-pre-line`}>{p.value}</td>
                  <td className={td}>
                    {p.vendor && (
                      <button
                        className={`text-left text-sm underline decoration-dotted ${p.vendor.status === 'avoid' ? 'text-error' : ''}`}
                        title={p.vendor.status === 'avoid' ? 'Marked avoid in the vendor database' : 'Open in the vendor database'}
                        onClick={() => setVendorOpen(p.vendor!.id)}
                      >
                        {p.vendor.name}
                      </button>
                    )}
                  </td>
                  <td className={td}>
                    <span className={`rounded-full px-2 py-0.5 text-xs ${PLAN_TONE[p.status]}`}>{p.status}</span>
                  </td>
                  <td className={`${td} whitespace-nowrap text-right tabular-nums`}>{money(p.supplier_cost)}</td>
                  <td className={`${td} whitespace-nowrap text-right tabular-nums`}>{money(p.client_cost)}</td>
                  <td className={td}>
                    <button
                      onClick={() => setProofFor(p.id)}
                      title={needsProof ? 'Locked, but no proof yet' : `${p.proof.length} proof`}
                      className={`inline-flex items-center gap-0.5 rounded-full px-1.5 text-xs tabular-nums hover:bg-surface ${needsProof ? 'text-warning' : p.proof.length ? '' : 'text-on-surface-variant opacity-60'}`}
                    >
                      <Icon name={needsProof ? 'report' : 'attach_file'} className="!text-base" />
                      {p.proof.length || ''}
                    </button>
                  </td>
                  <td className={`${td} hidden text-xs text-on-surface-variant lg:table-cell`}>{p.last_source}</td>
                  {isAdmin && (
                    <td className={`${td} whitespace-nowrap text-right`}>
                      <Button variant="text" className="!h-7 !px-2" title="Edit" onClick={() => setEditing(p)}>
                        <Icon name="edit" />
                      </Button>
                      <Button
                        variant="text"
                        className="!h-7 !px-2"
                        title="Remove this line (logged; its proof stays on the event)"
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
          {totals.lines_with_costs > 0 && !filter && (
            <tfoot>
              <tr className="border-t-2 border-outline-variant font-medium">
                <td className={td} colSpan={5}>
                  Total ({totals.currency}, excl. GST)
                </td>
                <td className={`${td} whitespace-nowrap text-right tabular-nums`}>{money(totals.supplier_cost)}</td>
                <td className={`${td} whitespace-nowrap text-right tabular-nums`}>{money(totals.client_cost)}</td>
                <td className={td} colSpan={cols - 7} />
              </tr>
            </tfoot>
          )}
        </table>
      ) : (
        <p className="px-3 py-6 text-center text-sm text-on-surface-variant">Nothing in the plan yet. The Event Producer fills it from emails, or add lines yourself.</p>
      )}
      {filter && totals.lines_with_costs > 0 && (
        <p className="px-3 text-xs text-on-surface-variant">Totals are for the whole event: clear the filter to see them (a line in several areas isn't split).</p>
      )}
      {error && <p className="text-sm text-error">{error}</p>}
      {isAdmin && (
        <Button variant="text" onClick={() => setEditing('new')}>
          <Icon name="add" /> Add to the plan
        </Button>
      )}
      {editing && (
        <PlanForm eventId={eventId} item={editing === 'new' ? undefined : editing} currency={totals.currency} areas={areas} onClose={() => setEditing(null)} />
      )}
      {vendorOpen && <VendorPanel id={vendorOpen} onClose={() => setVendorOpen(null)} onChanged={() => useTracker.getState().select(eventId)} />}
      {proofLine && (
        <ProofPanel
          eventId={eventId}
          planItemId={proofLine.id}
          title={`${proofLine.area} / ${proofLine.field}`}
          proofs={proofLine.proof}
          isAdmin={isAdmin}
          onClose={() => setProofFor(null)}
        />
      )}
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

/** Guests and billing references, as short lines under the event's name. */
function EventFacts({ ev }: { ev: TrackerEvent }) {
  const rows: [string, ReactNode][] = []
  if (ev.dietary) rows.push(['Dietary', ev.dietary])
  if (ev.guest_list_url)
    rows.push([
      'Guest list',
      <a href={ev.guest_list_url} target="_blank" rel="noreferrer noopener" className="underline">
        open
      </a>,
    ])
  if (ev.guest_notes) rows.push(['Guests', ev.guest_notes])
  const billing = [
    ev.client_po && `PO ${ev.client_po}`,
    ev.quote_numbers.length > 0 && `Quote ${ev.quote_numbers.join(', ')}`,
    ev.invoice_numbers.length > 0 && `Invoice ${ev.invoice_numbers.join(', ')}`,
    ev.payment_terms,
  ].filter(Boolean)
  if (billing.length) rows.push(['Billing', billing.join(' · ')])
  if (!rows.length) return null
  return (
    <dl className="mt-1 grid grid-cols-[auto_1fr] gap-x-3 text-sm">
      {rows.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-xs leading-5 text-on-surface-variant">{k}</dt>
          <dd className="whitespace-pre-line">{v}</dd>
        </div>
      ))}
    </dl>
  )
}

/** The pool this event draws on, with its live balance from the invoicing app. */
function Funding({ ev, clientCost }: { ev: TrackerEvent; clientCost: number }) {
  const { pools, error } = usePools(ev.pool_id ? ev.client_id : '')
  if (!ev.pool_id) return null
  const pool: BudgetPool | undefined = pools.find((p) => p.id === ev.pool_id)
  // only compared when both are in the same currency (pools are kept in SGD)
  const short = pool && pool.currency === ev.currency && clientCost > pool.balance
  return (
    <p className="mt-1 flex flex-wrap items-center gap-x-2 text-sm">
      <Icon name="savings" className="!text-base text-on-surface-variant" />
      <span className="text-xs text-on-surface-variant">Funding</span>
      <span>{ev.pool_name || pool?.name}</span>
      {pool && (
        <span className="text-on-surface-variant tabular-nums">
          · {pool.currency} {roundMoney(pool.balance)} left
        </span>
      )}
      {short && (
        <span className="inline-flex items-center gap-1 text-error">
          <Icon name="warning" className="!text-sm" />
          the plan charges {ev.currency} {roundMoney(clientCost)}, more than the pool holds
        </span>
      )}
      {error && <span className="text-xs text-on-surface-variant">(balance unavailable: {error})</span>}
    </p>
  )
}

/** The event tracker: clients → a client's events → one event's plan, open items and log. */
export default function EventsView() {
  const { events, loaded, level, client, snapshot, error, load, goClients, goClient, goVendors } = useTracker()
  const isAdmin = useHub((s) => s.auth.authenticated)
  const [tab, setTab] = useState<'plan' | 'open' | 'log'>('plan')
  const [form, setForm] = useState<'new' | 'edit' | null>(null)
  const [eventProof, setEventProof] = useState(false)
  useEffect(() => {
    load()
    const t = setInterval(load, 30_000)
    return () => clearInterval(t)
  }, [load])

  const group = groupByClient(events).find((g) => g.key === client)
  const ev = level === 'event' ? snapshot?.event : undefined
  const open = snapshot?.open_items.filter((i) => i.status === 'open') ?? []
  const overdue = open.filter((i) => i.overdue).length
  const totals = snapshot?.totals
  const missingCosts = totals ? totals.missing_supplier_cost + totals.missing_client_cost : 0
  // a new event made from a client's page starts with that client
  const preset = group && level !== 'clients' ? { client: group.name, client_id: group.key.startsWith('id:') ? group.key.slice(3) : '' } : undefined
  const crumb = 'rounded-full px-2 py-0.5 hover:bg-surface text-on-surface-variant'

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-y-auto rounded-3xl bg-surface-container p-4">
      <header className="flex flex-wrap items-center gap-1">
        <Icon name="event_note" />
        <nav className="flex min-w-0 flex-wrap items-center gap-0.5 text-lg" aria-label="Breadcrumb">
          {level === 'clients' ? (
            <h1 className="px-2 font-semibold">Events</h1>
          ) : (
            <button className={crumb} onClick={goClients}>
              Events
            </button>
          )}
          {level === 'vendors' && (
            <>
              <Icon name="chevron_right" className="text-on-surface-variant" />
              <h1 className="px-2 font-semibold">Vendors</h1>
            </>
          )}
          {(level === 'events' || level === 'event') && group && (
            <>
              <Icon name="chevron_right" className="text-on-surface-variant" />
              {level === 'events' ? (
                <h1 className="px-2 font-semibold">{group.name || 'No client'}</h1>
              ) : (
                <button className={crumb} onClick={() => goClient(group.key)}>
                  {group.name || 'No client'}
                </button>
              )}
            </>
          )}
          {level === 'event' && ev && (
            <>
              <Icon name="chevron_right" className="text-on-surface-variant" />
              <h1 className="truncate px-2 font-semibold">{ev.name}</h1>
            </>
          )}
        </nav>
        <span className="ml-auto flex gap-2">
          {level !== 'vendors' && (
            <Button variant="text" onClick={goVendors}>
              <Icon name="storefront" /> Vendors
            </Button>
          )}
          {isAdmin && level !== 'vendors' && level !== 'event' && (
            <Button variant="tonal" onClick={() => setForm('new')}>
              <Icon name="add" /> New event
            </Button>
          )}
        </span>
      </header>
      {error && <p className="text-sm text-error">{error}</p>}

      {loaded && !events.length && level !== 'vendors' && (
        <div className="mx-auto max-w-lg space-y-2 py-10 text-center text-sm text-on-surface-variant">
          <p className="text-base text-on-surface">No events yet.</p>
          <p>
            Create one for a real job. Then give the <b>Event Producer</b> an email (Board → New task → Process this email): it proposes one update to the plan and
            open items, which you approve, and drafts the replies for you to send.
          </p>
        </div>
      )}

      {level === 'vendors' && <VendorsView />}
      {(level === 'clients' || (level === 'events' && !group)) && <ClientsLevel />}
      {level === 'events' && group && <EventTiles group={group} />}
      {level === 'event' && !snapshot && <p className="text-sm text-on-surface-variant">Loading…</p>}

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
                {[ev.client, ev.event_date && `${eventDates(ev)} (${daysToGo(ev.event_date)})`, ev.id].filter(Boolean).join(' · ')}
              </p>
              {ev.notes && <p className="mt-1 whitespace-pre-line text-sm">{ev.notes}</p>}
              <EventFacts ev={ev} />
              <Funding ev={ev} clientCost={snapshot.totals.client_cost} />
              <div className="mt-1 flex flex-wrap items-center gap-3 text-xs">
                <button className="inline-flex items-center gap-1 text-on-surface-variant underline" onClick={() => setEventProof(true)}>
                  <Icon name="attach_file" className="!text-sm" />
                  Event proof{snapshot.proof.length ? ` (${snapshot.proof.length})` : ''}
                </button>
                {snapshot.locked_without_proof > 0 && (
                  <span className="inline-flex items-center gap-1 text-warning">
                    <Icon name="report" className="!text-sm" />
                    {snapshot.locked_without_proof} locked line{snapshot.locked_without_proof === 1 ? '' : 's'} without proof
                  </span>
                )}
              </div>
            </div>
            <div className="flex gap-4 text-sm">
              {ev.headcount != null && (
                <div title={ev.headcount_status === 'confirmed' ? 'Confirmed in writing' : 'An estimate'}>
                  <div className="text-xl font-semibold tabular-nums">
                    {ev.headcount.toLocaleString('en-SG')}
                    {ev.headcount_status === 'confirmed' ? (
                      <Icon name="lock" className="ml-0.5 !text-sm text-on-surface-variant" />
                    ) : (
                      <span className="ml-1 rounded-full bg-warning/20 px-1.5 align-middle text-[10px] font-normal">est.</span>
                    )}
                  </div>
                  <div className="text-xs text-on-surface-variant">guests</div>
                </div>
              )}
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
            {tab === 'plan' && <PlanTab snapshot={snapshot} isAdmin={isAdmin} />}
            {tab === 'open' && <OpenItemsTab eventId={ev.id} items={snapshot.open_items} isAdmin={isAdmin} />}
            {tab === 'log' && <ChangeLogTab />}
          </div>
        </>
      )}

      {form && <EventForm ev={form === 'edit' ? ev : undefined} preset={form === 'new' ? preset : undefined} onClose={() => setForm(null)} />}
      {eventProof && ev && snapshot && (
        <ProofPanel eventId={ev.id} planItemId={null} title={ev.name} proofs={snapshot.proof} isAdmin={isAdmin} onClose={() => setEventProof(false)} />
      )}
    </div>
  )
}
