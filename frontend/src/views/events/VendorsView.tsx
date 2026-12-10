import { useEffect, useState } from 'react'

import { Dialog, fieldClass } from '../../components/Dialog'
import { Button, Icon } from '../../components/ui'
import { api, type Vendor, type VendorDetail, type VendorIn, type VendorStatus } from '../../lib/api'
import { useHub } from '../../store/hub'
import { useTracker } from '../../store/tracker'
import { AreaPicker, VENDOR_TONE, label, money, td, th } from './common'

let areasCache: string[] | null = null

/** The standard plan areas (fetched once). */
function useAreas() {
  const [areas, setAreas] = useState<string[]>(areasCache ?? [])
  useEffect(() => {
    if (areasCache) return
    api
      .trackerAreas()
      .then((a) => {
        areasCache = a
        setAreas(a)
      })
      .catch(() => {})
  }, [])
  return areas
}

const STATUS_LABEL: Record<VendorStatus, string> = { preferred: 'Preferred', ok: 'OK', avoid: 'Avoid' }

export function VendorBadge({ status }: { status: VendorStatus }) {
  return <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-xs ${VENDOR_TONE[status]}`}>{STATUS_LABEL[status]}</span>
}

function Stars({ n }: { n: number | null }) {
  if (!n) return null
  return (
    <span className="whitespace-nowrap text-xs text-warning" title={`${n} of 5`}>
      {'★'.repeat(n)}
      <span className="opacity-30">{'★'.repeat(5 - n)}</span>
    </span>
  )
}

const EMPTY: VendorIn = {
  name: '',
  services: [],
  contact_name: '',
  email: '',
  phone: '',
  website: '',
  payment_terms: '',
  turnaround: '',
  rating: null,
  status: 'ok',
  notes: '',
}

export function VendorForm({ vendor, initial, onClose, onSaved }: { vendor?: Vendor; initial?: Partial<VendorIn>; onClose: () => void; onSaved?: (v: Vendor) => void }) {
  const areas = useAreas()
  const [form, setForm] = useState<VendorIn>(() => {
    if (!vendor) return { ...EMPTY, ...initial }
    // eslint-disable-next-line @typescript-eslint/no-unused-vars
    const { id, created_at, updated_at, lines, ...rest } = vendor
    return rest
  })
  const [error, setError] = useState('')
  const badUrl = !!form.website.trim() && !/^https?:\/\/\S+$/.test(form.website.trim())
  const badEmail = !!form.email.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(form.email.trim())
  const set = (k: keyof VendorIn) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value })
  const save = async () => {
    setError('')
    try {
      const saved = vendor ? await api.updateVendor(vendor.id, form) : await api.createVendor(form)
      onSaved?.(saved)
      onClose()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <Dialog title={vendor ? `Edit: ${vendor.name}` : 'New vendor'} onClose={onClose}>
      <div className="space-y-4">
        <div>
          <label className={label}>Name</label>
          <input className={fieldClass} value={form.name} onChange={set('name')} />
        </div>
        <div>
          <label className={label}>Services (the plan areas they supply)</label>
          <AreaPicker all={areas} value={form.services} onChange={(services) => setForm({ ...form, services })} />
        </div>
        <div className="flex flex-wrap gap-3">
          <div className="min-w-40 flex-1">
            <label className={label}>Status</label>
            <select className={fieldClass} value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value as VendorStatus })}>
              <option value="preferred">Preferred (agents suggest them first)</option>
              <option value="ok">OK</option>
              <option value="avoid">Avoid (agents flag them)</option>
            </select>
          </div>
          <div className="w-36">
            <label className={label}>Rating</label>
            <select className={fieldClass} value={form.rating ?? ''} onChange={(e) => setForm({ ...form, rating: e.target.value ? Number(e.target.value) : null })}>
              <option value="">Not rated</option>
              {[5, 4, 3, 2, 1].map((n) => (
                <option key={n} value={n}>
                  {'★'.repeat(n)}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <div className="min-w-40 flex-1">
            <label className={label}>Payment terms</label>
            <input className={fieldClass} value={form.payment_terms} placeholder="e.g. 50% deposit, balance 30 days" onChange={set('payment_terms')} />
          </div>
          <div className="min-w-40 flex-1">
            <label className={label}>Turnaround / lead time</label>
            <input className={fieldClass} value={form.turnaround} placeholder="e.g. quotes in 2 days, book 3 weeks ahead" onChange={set('turnaround')} />
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <div className="min-w-40 flex-1">
            <label className={label}>Contact name</label>
            <input className={fieldClass} value={form.contact_name} onChange={set('contact_name')} />
          </div>
          <div className="min-w-40 flex-1">
            <label className={label}>Email</label>
            <input className={fieldClass} value={form.email} onChange={set('email')} />
            {badEmail && <p className="mt-1 text-xs text-error">That isn't an email address.</p>}
          </div>
        </div>
        <div className="flex flex-wrap gap-3">
          <div className="min-w-40 flex-1">
            <label className={label}>Phone</label>
            <input className={fieldClass} value={form.phone} onChange={set('phone')} />
          </div>
          <div className="min-w-40 flex-1">
            <label className={label}>Website</label>
            <input className={fieldClass} value={form.website} placeholder="https://…" onChange={set('website')} />
            {badUrl && <p className="mt-1 text-xs text-error">Use a link starting with https://</p>}
          </div>
        </div>
        <div>
          <label className={label}>Our experience with them</label>
          <textarea rows={4} className={fieldClass} value={form.notes} placeholder="What went well, what to watch for, who to ask for…" onChange={set('notes')} />
        </div>
        {error && <p className="text-sm text-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="text" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} disabled={!form.name.trim() || badUrl || badEmail}>
            {vendor ? 'Save' : 'Add vendor'}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

/** One vendor: their details, notes, and the plan lines they've supplied. */
export function VendorPanel({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged?: () => void }) {
  const isAdmin = useHub((s) => s.auth.authenticated)
  const [v, setV] = useState<VendorDetail | null>(null)
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState('')
  const reload = () =>
    api
      .vendor(id)
      .then(setV)
      .catch((e: Error) => setError(e.message))
  useEffect(() => {
    reload()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])
  const remove = async () => {
    if (!v || !confirm(`Remove ${v.name} from the vendor database?`)) return
    try {
      await api.removeVendor(v.id)
      onChanged?.()
      onClose()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  const openEvent = (eventId: string) => {
    onClose()
    useHub.getState().setView('events')
    useTracker.getState().select(eventId)
  }
  return (
    <Dialog title={v?.name ?? 'Vendor'} onClose={onClose} wide>
      {!v ? (
        <p className="text-sm text-on-surface-variant">{error || 'Loading…'}</p>
      ) : (
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <VendorBadge status={v.status} />
            <Stars n={v.rating} />
            {v.services.map((s) => (
              <span key={s} className="rounded-full border border-outline-variant px-2 py-0.5 text-xs text-on-surface-variant">
                {s}
              </span>
            ))}
            {isAdmin && (
              <span className="ml-auto flex gap-1">
                <Button variant="text" className="!h-8 !px-2" onClick={() => setEditing(true)}>
                  <Icon name="edit" /> Edit
                </Button>
                <Button variant="text" className="!h-8 !px-2" title="Only a vendor on no plan line can be removed" onClick={remove}>
                  <Icon name="delete" />
                </Button>
              </span>
            )}
          </div>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            {(
              [
                ['Payment terms', v.payment_terms],
                ['Turnaround', v.turnaround],
                ['Contact', [v.contact_name, v.email, v.phone].filter(Boolean).join(' · ')],
              ] as const
            )
              .filter(([, val]) => val)
              .map(([k, val]) => (
                <div key={k} className="contents">
                  <dt className="text-xs leading-5 text-on-surface-variant">{k}</dt>
                  <dd>{val}</dd>
                </div>
              ))}
            {v.website && (
              <div className="contents">
                <dt className="text-xs leading-5 text-on-surface-variant">Website</dt>
                <dd>
                  <a href={v.website} target="_blank" rel="noreferrer noopener" className="underline">
                    {v.website.replace(/^https?:\/\//, '')}
                  </a>
                </dd>
              </div>
            )}
          </dl>
          {v.notes && <p className="whitespace-pre-line rounded-2xl bg-surface px-3 py-2">{v.notes}</p>}
          <div>
            <h3 className="mb-1 text-xs font-semibold uppercase tracking-wide text-on-surface-variant">
              Worked with us on {v.events} event{v.events === 1 ? '' : 's'}
            </h3>
            {v.history.length ? (
              <table className="w-full">
                <thead>
                  <tr>
                    <th className={th}>Event</th>
                    <th className={th}>Line</th>
                    <th className={th}>Status</th>
                    <th className={`${th} text-right`}>Supplier cost</th>
                  </tr>
                </thead>
                <tbody>
                  {v.history.map((h) => (
                    <tr key={h.line_id} className="border-t border-outline-variant">
                      <td className={td}>
                        <button className="text-left underline" onClick={() => openEvent(h.event_id)}>
                          {h.event}
                        </button>
                        <div className="text-xs text-on-surface-variant">{[h.client, h.event_date].filter(Boolean).join(' · ')}</div>
                      </td>
                      <td className={td}>
                        {h.area} / {h.field}
                        <div className="text-xs text-on-surface-variant">{h.value}</div>
                      </td>
                      <td className={td}>{h.status}</td>
                      <td className={`${td} whitespace-nowrap text-right tabular-nums`}>{h.supplier_cost != null ? `${h.currency} ${money(h.supplier_cost)}` : ''}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="text-on-surface-variant">No plan lines yet. Pick this vendor on a plan line and it shows here.</p>
            )}
          </div>
          {error && <p className="text-error">{error}</p>}
        </div>
      )}
      {editing && v && (
        <VendorForm
          vendor={v}
          onClose={() => setEditing(false)}
          onSaved={() => {
            reload()
            onChanged?.()
          }}
        />
      )}
    </Dialog>
  )
}

/** The vendor database: who we work with and what it's like. */
export function VendorsView() {
  const isAdmin = useHub((s) => s.auth.authenticated)
  const areas = useAreas()
  const [q, setQ] = useState('')
  const [area, setArea] = useState('')
  const [status, setStatus] = useState('')
  const [list, setList] = useState<Vendor[] | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const [error, setError] = useState('')
  const [tick, setTick] = useState(0)
  useEffect(() => {
    const t = setTimeout(
      () =>
        api
          .vendors(q, area, status)
          .then((v) => {
            setList(v)
            setError('')
          })
          .catch((e: Error) => setError(e.message)),
      200,
    )
    return () => clearTimeout(t)
  }, [q, area, status, tick])
  const refresh = () => setTick((n) => n + 1)
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-48 flex-1">
          <Icon name="search" className="pointer-events-none absolute left-2.5 top-2 !text-lg text-on-surface-variant" />
          <input className={`${fieldClass} pl-9`} value={q} placeholder="Search names, contacts, notes…" onChange={(e) => setQ(e.target.value)} />
        </div>
        <select className={`${fieldClass} !w-auto`} value={area} onChange={(e) => setArea(e.target.value)}>
          <option value="">All services</option>
          {areas.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
        <select className={`${fieldClass} !w-auto`} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">Any status</option>
          <option value="preferred">Preferred</option>
          <option value="ok">OK</option>
          <option value="avoid">Avoid</option>
        </select>
        {isAdmin && (
          <Button variant="tonal" onClick={() => setAdding(true)}>
            <Icon name="add" /> New vendor
          </Button>
        )}
      </div>
      {error && <p className="text-sm text-error">{error}</p>}
      {list && list.length > 0 && (
        <div className="rounded-2xl bg-surface-container-high p-2">
          <table className="w-full text-sm">
            <thead>
              <tr>
                <th className={th}>Vendor</th>
                <th className={th}>Services</th>
                <th className={th}>Status</th>
                <th className={`${th} hidden md:table-cell`}>Payment terms</th>
                <th className={`${th} hidden md:table-cell`}>Turnaround</th>
                <th className={`${th} text-right`}>Lines</th>
              </tr>
            </thead>
            <tbody>
              {list.map((v) => (
                <tr key={v.id} className="cursor-pointer border-t border-outline-variant hover:bg-surface" onClick={() => setOpen(v.id)}>
                  <td className={td}>
                    <div className="font-medium">{v.name}</div>
                    <Stars n={v.rating} />
                  </td>
                  <td className={`${td} text-xs text-on-surface-variant`}>{v.services.join(', ')}</td>
                  <td className={td}>
                    <VendorBadge status={v.status} />
                  </td>
                  <td className={`${td} hidden md:table-cell`}>{v.payment_terms}</td>
                  <td className={`${td} hidden md:table-cell`}>{v.turnaround}</td>
                  <td className={`${td} text-right tabular-nums`}>{v.lines || ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {list && !list.length && (
        <p className="py-6 text-center text-sm text-on-surface-variant">
          {q || area || status ? 'No vendor matches.' : 'No vendors yet. Add the suppliers you work with, and the agents will suggest them first.'}
        </p>
      )}
      {open && <VendorPanel id={open} onClose={() => setOpen(null)} onChanged={refresh} />}
      {adding && <VendorForm onClose={() => setAdding(false)} onSaved={refresh} />}
    </div>
  )
}

/** On a plan line: search the vendor database, pick one, or add a new one. */
export function VendorPicker({ value, onChange, area }: { value: Vendor | { id: string; name: string; status: VendorStatus } | null; onChange: (v: { id: string; name: string; status: VendorStatus } | null) => void; area?: string }) {
  const [q, setQ] = useState('')
  const [found, setFound] = useState<Vendor[]>([])
  const [adding, setAdding] = useState(false)
  useEffect(() => {
    if (value) return
    const t = setTimeout(() => {
      // with no words, suggest vendors for the line's area
      api
        .vendors(q, q ? '' : (area ?? ''))
        .then((v) => setFound(v.slice(0, 8)))
        .catch(() => setFound([]))
    }, 200)
    return () => clearTimeout(t)
  }, [q, area, value])
  if (value)
    return (
      <div className="flex items-center gap-2 rounded-xl border border-outline-variant bg-surface px-3 py-2 text-sm">
        <Icon name="storefront" className="!text-base text-on-surface-variant" />
        <span className="flex-1 font-medium">{value.name}</span>
        <VendorBadge status={value.status} />
        <button type="button" className="text-on-surface-variant hover:text-on-surface" title="Take the vendor off this line" onClick={() => onChange(null)}>
          <Icon name="close" className="!text-base" />
        </button>
      </div>
    )
  return (
    <div className="space-y-1.5">
      <input className={fieldClass} value={q} placeholder="Search the vendor database…" onChange={(e) => setQ(e.target.value)} />
      <div className="flex flex-wrap gap-1.5">
        {found.map((v) => (
          <button
            key={v.id}
            type="button"
            onClick={() => onChange({ id: v.id, name: v.name, status: v.status })}
            className={`rounded-full border px-3 py-1 text-xs hover:bg-surface ${v.status === 'avoid' ? 'border-error text-error' : v.status === 'preferred' ? 'border-success' : 'border-outline-variant'}`}
            title={[v.services.join(', '), v.payment_terms, v.status === 'avoid' ? 'Marked avoid' : ''].filter(Boolean).join(' · ')}
          >
            {v.status === 'preferred' && <Icon name="star" className="!text-xs" filled />} {v.name}
          </button>
        ))}
        <button type="button" onClick={() => setAdding(true)} className="rounded-full px-2 py-1 text-xs text-primary underline">
          + New vendor{q.trim() ? ` “${q.trim()}”` : ''}
        </button>
      </div>
      {adding && (
        <VendorForm
          initial={{ name: q.trim(), services: area ? [area] : [] }}
          onClose={() => setAdding(false)}
          onSaved={(v) => onChange({ id: v.id, name: v.name, status: v.status })}
        />
      )}
    </div>
  )
}
