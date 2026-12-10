import type { ReactNode } from 'react'

import { Icon } from '../../components/ui'
import type { TrackerEvent, VendorStatus } from '../../lib/api'
import { clientKey } from '../../store/tracker'

export const label = 'mb-1.5 block text-xs font-medium text-on-surface-variant'
export const th = 'px-3 py-2 text-left text-xs font-medium text-on-surface-variant'
export const td = 'px-3 py-2 align-top'

/** Amounts as the hub stores them: two decimals, thousands separated. */
export function money(v: number | null | undefined) {
  return v == null ? '' : v.toLocaleString('en-SG', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

/** Whole amounts for tiles, e.g. 12,400. */
export function roundMoney(v: number) {
  return v.toLocaleString('en-SG', { maximumFractionDigits: 0 })
}

/** '' → no amount; otherwise a non-negative number with at most two decimals. */
export function parseMoney(s: string): number | null | 'bad' {
  const t = s.replace(/[,\s]/g, '')
  if (!t) return null
  return /^\d+(\.\d{1,2})?$/.test(t) ? Number(t) : 'bad'
}

export function daysFrom(date: string | null) {
  if (date == null) return null
  return Math.round((new Date(date + 'T00:00:00').getTime() - new Date().setHours(0, 0, 0, 0)) / 86_400_000)
}

export function daysToGo(date: string | null) {
  const days = daysFrom(date)
  if (days == null) return ''
  return days === 0 ? 'today' : days > 0 ? `in ${days} day${days === 1 ? '' : 's'}` : `${-days} days ago`
}

/** "14 Mar 2027", or "14–16 Mar 2027" for a multi-day event. */
export function eventDates(ev: Pick<TrackerEvent, 'event_date' | 'end_date'>) {
  if (!ev.event_date) return ''
  const fmt = (d: string, o: Intl.DateTimeFormatOptions) => new Date(d + 'T00:00:00').toLocaleDateString('en-SG', o)
  const full: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short', year: 'numeric' }
  if (!ev.end_date || ev.end_date === ev.event_date) return fmt(ev.event_date, full)
  const sameMonth = ev.event_date.slice(0, 7) === ev.end_date.slice(0, 7)
  return `${fmt(ev.event_date, sameMonth ? { day: 'numeric' } : { day: 'numeric', month: 'short' })}–${fmt(ev.end_date, full)}`
}

export function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <fieldset className="space-y-3 rounded-2xl border border-outline-variant px-3 pb-3 pt-1">
      <legend className="px-1 text-xs font-semibold uppercase tracking-wide text-on-surface-variant">{title}</legend>
      {children}
    </fieldset>
  )
}

export const VENDOR_TONE: Record<VendorStatus, string> = {
  preferred: 'bg-success/15 text-success',
  ok: 'bg-surface-container-highest text-on-surface-variant',
  avoid: 'bg-error-container text-error',
}

export interface ClientGroup {
  key: string
  name: string
  linked: boolean
  events: TrackerEvent[]
}

/** Events grouped by client; the name shown is the most recent event's. */
export function groupByClient(events: TrackerEvent[]): ClientGroup[] {
  const groups = new Map<string, ClientGroup>()
  for (const e of events) {
    const key = clientKey(e)
    const g = groups.get(key) ?? { key, name: e.client.trim(), linked: !!e.client_id, events: [] }
    g.events.push(e)
    if (!g.name && e.client.trim()) g.name = e.client.trim()
    groups.set(key, g)
  }
  return [...groups.values()]
}

/** The standard areas as chips to tick; a line can sit in several. */
export function AreaPicker({ all, value, onChange }: { all: string[]; value: string[]; onChange: (v: string[]) => void }) {
  const legacy = value.filter((a) => !all.includes(a))
  return (
    <div className="flex flex-wrap gap-1.5">
      {all.map((a) => {
        const on = value.includes(a)
        return (
          <button
            key={a}
            type="button"
            aria-pressed={on}
            onClick={() => onChange(on ? value.filter((x) => x !== a) : all.filter((x) => x === a || value.includes(x)))}
            className={`rounded-full border px-3 py-1 text-xs ${on ? 'border-primary bg-primary-container font-medium text-on-primary-container' : 'border-outline-variant text-on-surface-variant hover:bg-surface'}`}
          >
            {on && <Icon name="check" className="!text-sm" />} {a}
          </button>
        )
      })}
      {legacy.length > 0 && <p className="w-full text-xs text-warning">Old area “{legacy.join(', ')}” isn't a standard one: pick the standard areas instead.</p>}
    </div>
  )
}
