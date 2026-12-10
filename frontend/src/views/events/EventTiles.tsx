import { useState } from 'react'

import { Icon } from '../../components/ui'
import type { TrackerEvent } from '../../lib/api'
import { useTracker } from '../../store/tracker'
import { daysFrom, daysToGo, eventDates, roundMoney, type ClientGroup } from './common'

function EventTile({ ev }: { ev: TrackerEvent }) {
  const select = useTracker((s) => s.select)
  const t = ev.totals
  const lines = ev.lines ?? 0
  const locked = ev.locked ?? 0
  const missing = t ? t.missing_supplier_cost + t.missing_client_cost : 0
  const past = (daysFrom(ev.end_date ?? ev.event_date) ?? 0) < 0
  const flags = [
    missing > 0 && `${missing} cost${missing === 1 ? '' : 's'} missing`,
    (ev.locked_without_proof ?? 0) > 0 && `${ev.locked_without_proof} locked without proof`,
  ].filter(Boolean) as string[]
  return (
    <button
      onClick={() => select(ev.id)}
      className={`flex flex-col gap-3 rounded-2xl bg-surface p-4 text-left transition hover:ring-2 hover:ring-primary/40 ${ev.status === 'closed' ? 'opacity-60' : ''}`}
    >
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-base font-semibold">{ev.name}</h3>
          <p className="text-sm text-on-surface-variant">
            {ev.event_date ? (
              <>
                {eventDates(ev)} · <span className={past ? '' : 'font-medium text-on-surface'}>{past ? 'past' : daysToGo(ev.event_date)}</span>
              </>
            ) : (
              'No date yet'
            )}
          </p>
        </div>
        {ev.status === 'closed' && <span className="rounded-full bg-surface-container-highest px-2 text-xs">closed</span>}
      </div>

      <div className="flex flex-wrap gap-5">
        {ev.headcount != null && (
          <div title={ev.headcount_status === 'confirmed' ? 'Confirmed in writing' : 'An estimate'}>
            <div className="text-lg font-semibold tabular-nums">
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
        {t && t.lines_with_costs > 0 && (
          <div title={`Client ${roundMoney(t.client_cost)} − supplier ${roundMoney(t.supplier_cost)} ${t.currency}, excl. GST`}>
            <div className={`text-lg font-semibold tabular-nums ${t.margin < 0 ? 'text-error' : ''}`}>
              {roundMoney(t.margin)}
              {t.margin_pct != null && <span className="ml-1 text-sm font-normal text-on-surface-variant">{t.margin_pct}%</span>}
            </div>
            <div className="text-xs text-on-surface-variant">margin ({t.currency})</div>
          </div>
        )}
        <div>
          <div className="text-lg font-semibold tabular-nums">
            {ev.open_items ?? 0}
            {(ev.overdue ?? 0) > 0 && <span className="ml-1 text-sm font-medium text-error">{ev.overdue} overdue</span>}
          </div>
          <div className="text-xs text-on-surface-variant">open items</div>
        </div>
      </div>

      <div>
        <div className="mb-1 flex justify-between text-xs text-on-surface-variant">
          <span>Plan</span>
          <span className="tabular-nums">
            {locked} of {lines} locked
          </span>
        </div>
        <div className="h-1.5 overflow-hidden rounded-full bg-surface-container-highest">
          <div className="h-full rounded-full bg-primary" style={{ width: lines ? `${(locked / lines) * 100}%` : 0 }} />
        </div>
      </div>

      {(ev.pool_name || flags.length > 0) && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
          {ev.pool_name && (
            <span className="inline-flex items-center gap-1 text-on-surface-variant" title="Funding pool in the invoicing app">
              <Icon name="savings" className="!text-sm" />
              {ev.pool_name}
            </span>
          )}
          {flags.map((f) => (
            <span key={f} className="inline-flex items-center gap-1 text-warning">
              <Icon name="report" className="!text-sm" />
              {f}
            </span>
          ))}
        </div>
      )}
    </button>
  )
}

/** Level 2: a client's events as tiles; upcoming first, then past, closed hidden by default. */
export function EventTiles({ group }: { group: ClientGroup }) {
  const [showClosed, setShowClosed] = useState(false)
  const order = (e: TrackerEvent) => {
    const d = daysFrom(e.end_date ?? e.event_date)
    // upcoming soonest first, then undated, then past most recent first
    return d == null ? [1, 0] : d >= 0 ? [0, d] : [2, -d]
  }
  const sorted = [...group.events].sort((a, b) => {
    const [ga, da] = order(a)
    const [gb, db] = order(b)
    return ga - gb || da - db
  })
  const closed = sorted.filter((e) => e.status === 'closed').length
  const shown = sorted.filter((e) => showClosed || e.status === 'active')
  return (
    <div className="space-y-3">
      {shown.length ? (
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {shown.map((e) => (
            <EventTile key={e.id} ev={e} />
          ))}
        </div>
      ) : (
        <p className="py-6 text-center text-sm text-on-surface-variant">No active events for this client.</p>
      )}
      {closed > 0 && (
        <button className="text-xs text-on-surface-variant underline" onClick={() => setShowClosed(!showClosed)}>
          {showClosed ? 'Hide' : 'Show'} {closed} closed
        </button>
      )}
    </div>
  )
}
