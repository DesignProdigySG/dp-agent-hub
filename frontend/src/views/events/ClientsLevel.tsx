import { useState } from 'react'

import { Icon } from '../../components/ui'
import type { TrackerEvent } from '../../lib/api'
import { useTracker } from '../../store/tracker'
import { daysFrom, daysToGo, eventDates, groupByClient, roundMoney, type ClientGroup } from './common'

/** Margin of the given events, per currency, e.g. "SGD 12,400 · USD 3,000". */
export function marginByCurrency(events: TrackerEvent[]) {
  const sums = new Map<string, number>()
  for (const e of events) {
    if (!e.totals?.lines_with_costs) continue
    sums.set(e.totals.currency, (sums.get(e.totals.currency) ?? 0) + e.totals.margin)
  }
  return [...sums].map(([cur, v]) => `${cur} ${roundMoney(v)}`).join(' · ')
}

function Stat({ value, label, tone = '' }: { value: string | number; label: string; tone?: string }) {
  return (
    <div>
      <div className={`text-lg font-semibold tabular-nums ${tone}`}>{value}</div>
      <div className="text-xs text-on-surface-variant">{label}</div>
    </div>
  )
}

function ClientTile({ g }: { g: ClientGroup }) {
  const goClient = useTracker((s) => s.goClient)
  const active = g.events.filter((e) => e.status === 'active')
  const upcoming = active
    .filter((e) => (daysFrom(e.end_date ?? e.event_date) ?? 0) >= 0)
    .sort((a, b) => (a.event_date ?? '9999').localeCompare(b.event_date ?? '9999'))
  const next = upcoming.find((e) => e.event_date)
  const overdue = active.reduce((n, e) => n + (e.overdue ?? 0), 0)
  const margin = marginByCurrency(upcoming)
  return (
    <button
      onClick={() => goClient(g.key)}
      className="flex flex-col gap-3 rounded-2xl bg-surface p-4 text-left transition hover:ring-2 hover:ring-primary/40"
    >
      <div className="flex items-center gap-2">
        <h3 className="truncate text-base font-semibold">{g.name || 'No client'}</h3>
        {g.linked && <Icon name="link" className="!text-base text-on-surface-variant" />}
        <Icon name="chevron_right" className="ml-auto text-on-surface-variant" />
      </div>
      <p className="text-sm text-on-surface-variant">
        {next ? (
          <>
            Next: <b className="text-on-surface">{next.name}</b> · {eventDates(next)} ({daysToGo(next.event_date)})
          </>
        ) : (
          'Nothing coming up'
        )}
      </p>
      <div className="flex flex-wrap gap-5">
        <Stat value={active.length} label={`active event${active.length === 1 ? '' : 's'}`} />
        <Stat value={overdue} label="overdue" tone={overdue ? 'text-error' : ''} />
        {margin && <Stat value={margin} label="margin, upcoming" />}
        {g.events.length > active.length && <Stat value={g.events.length - active.length} label="closed" tone="text-on-surface-variant" />}
      </div>
    </button>
  )
}

/** Level 1: one tile per client. */
export function ClientsLevel() {
  const events = useTracker((s) => s.events)
  const [showClosed, setShowClosed] = useState(false)
  const groups = groupByClient(events)
  const shown = groups
    .filter((g) => showClosed || g.events.some((e) => e.status === 'active'))
    .sort((a, b) => {
      // soonest upcoming event first; no client last
      if (!a.name !== !b.name) return a.name ? -1 : 1
      const soon = (g: ClientGroup) =>
        g.events
          .filter((e) => e.status === 'active' && e.event_date)
          .map((e) => e.event_date as string)
          .sort()[0] ?? '9999'
      return soon(a).localeCompare(soon(b)) || a.name.localeCompare(b.name)
    })
  const hidden = groups.length - groups.filter((g) => g.events.some((e) => e.status === 'active')).length
  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {shown.map((g) => (
          <ClientTile key={g.key} g={g} />
        ))}
      </div>
      {hidden > 0 && (
        <button className="text-xs text-on-surface-variant underline" onClick={() => setShowClosed(!showClosed)}>
          {showClosed ? 'Hide' : 'Show'} {hidden} client{hidden === 1 ? '' : 's'} with only closed events
        </button>
      )}
    </div>
  )
}
