import { useEffect, useState } from 'react'

import { fieldClass } from '../../components/Dialog'
import { Icon } from '../../components/ui'
import { api, type BudgetPool, type InvoicingClient } from '../../lib/api'
import { label, roundMoney } from './common'

/** A client's budget pools from the invoicing app ('' client: none). */
export function usePools(clientId: string) {
  const [state, setState] = useState<{ pools: BudgetPool[]; error: string; loading: boolean }>({ pools: [], error: '', loading: false })
  useEffect(() => {
    if (!clientId) {
      setState({ pools: [], error: '', loading: false })
      return
    }
    let live = true
    setState((s) => ({ ...s, loading: true }))
    api
      .invoicingPools(clientId)
      .then((r) => live && setState({ pools: r.pools ?? [], error: r.error ?? '', loading: false }))
      .catch((e: Error) => live && setState({ pools: [], error: e.message, loading: false }))
    return () => {
      live = false
    }
  }, [clientId])
  return state
}

/** Pools in tree order (each parent followed by its sub-pools), with their depth. */
export function poolTree(pools: BudgetPool[]): { pool: BudgetPool; depth: number }[] {
  const ids = new Set(pools.map((p) => p.id))
  const kids = new Map<string | null, BudgetPool[]>()
  for (const p of pools) {
    const parent = p.parent_pool_id && ids.has(p.parent_pool_id) ? p.parent_pool_id : null
    kids.set(parent, [...(kids.get(parent) ?? []), p])
  }
  const out: { pool: BudgetPool; depth: number }[] = []
  const walk = (parent: string | null, depth: number) => {
    for (const p of (kids.get(parent) ?? []).sort((a, b) => a.name.localeCompare(b.name))) {
      out.push({ pool: p, depth })
      if (depth < 10) walk(p.id, depth + 1)
    }
  }
  walk(null, 0)
  return out
}

/** The client's name, linked to the invoicing app's client when one matches. */
export function ClientPicker({ name, clientId, onChange }: { name: string; clientId: string; onChange: (name: string, clientId: string) => void }) {
  const [found, setFound] = useState<InvoicingClient[]>([])
  const [notice, setNotice] = useState('')
  useEffect(() => {
    if (clientId) return
    const t = setTimeout(() => {
      api
        .invoicingClients(name.trim())
        .then((r) => {
          setFound((r.clients ?? []).slice(0, 6))
          setNotice(r.error ?? '')
        })
        .catch(() => setFound([]))
    }, 250)
    return () => clearTimeout(t)
  }, [name, clientId])
  return (
    <div>
      <label className={label}>Client</label>
      {clientId ? (
        <div className="flex items-center gap-2 rounded-xl border border-outline-variant bg-surface px-3 py-2 text-sm">
          <Icon name="link" className="!text-base text-primary" />
          <span className="flex-1 font-medium">{name}</span>
          <span className="text-xs text-on-surface-variant">invoicing app</span>
          <button type="button" title="Unlink (keep the name)" className="text-on-surface-variant hover:text-on-surface" onClick={() => onChange(name, '')}>
            <Icon name="close" className="!text-base" />
          </button>
        </div>
      ) : (
        <>
          <input className={fieldClass} value={name} placeholder="Type to find the client in the invoicing app" onChange={(e) => onChange(e.target.value, '')} />
          {found.length > 0 && (
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {found.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => onChange(c.name, c.id)}
                  className="inline-flex items-center gap-1 rounded-full border border-outline-variant px-3 py-1 text-xs hover:bg-surface"
                >
                  <Icon name="link" className="!text-xs" /> {c.name}
                </button>
              ))}
            </div>
          )}
          {notice && <p className="mt-1 text-xs text-on-surface-variant">{notice} You can type the name for now.</p>}
        </>
      )}
    </div>
  )
}

/** Which of the client's pools (e.g. MDF) the event draws on. */
export function PoolPicker({ clientId, poolId, poolName, onChange }: { clientId: string; poolId: string; poolName: string; onChange: (id: string, name: string) => void }) {
  const { pools, error, loading } = usePools(clientId)
  const tree = poolTree(pools)
  const known = pools.some((p) => p.id === poolId)
  return (
    <div>
      <label className={label}>Funding (the client's budget pool, e.g. MDF)</label>
      {!clientId ? (
        <p className="text-xs text-on-surface-variant">Link the client to the invoicing app first, then pick the pool this event draws on.</p>
      ) : (
        <>
          <select
            className={fieldClass}
            value={poolId}
            disabled={loading}
            onChange={(e) => {
              const p = pools.find((x) => x.id === e.target.value)
              onChange(p?.id ?? '', p?.name ?? '')
            }}
          >
            <option value="">{loading ? 'Loading pools…' : 'No pool'}</option>
            {poolId && !known && <option value={poolId}>{poolName || poolId} (as saved)</option>}
            {tree.map(({ pool, depth }) => (
              <option key={pool.id} value={pool.id}>
                {'  '.repeat(depth)}
                {depth ? '↳ ' : ''}
                {pool.name} · {pool.currency} {roundMoney(pool.balance)} left
              </option>
            ))}
          </select>
          {error && <p className="mt-1 text-xs text-on-surface-variant">{error}</p>}
          {!error && !loading && !pools.length && <p className="mt-1 text-xs text-on-surface-variant">This client has no pools in the invoicing app yet.</p>}
        </>
      )}
    </div>
  )
}
