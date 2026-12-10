import { useCallback, useEffect, useState } from 'react'

import { AgentBadge } from '../../components/AgentBadge'
import { Dialog, fieldClass } from '../../components/Dialog'
import { Button, Icon, formatWhen } from '../../components/ui'
import { api, type EmailChannel, type EmailChannelIn, type EmailLogItem, type EmailStatus } from '../../lib/api'
import { useHub } from '../../store/hub'

const label = 'mb-1.5 block text-xs font-medium text-on-surface-variant'

const OUTCOME: Record<EmailLogItem['outcome'], string> = {
  task: 'task started',
  context: 'kept as context',
  skipped: 'skipped',
  waiting: 'waiting',
}

function ChannelForm({ ch, onClose, onSaved }: { ch?: EmailChannel; onClose: () => void; onSaved: () => void }) {
  const agents = useHub((s) => s.agents)
  const [form, setForm] = useState<EmailChannelIn>({
    address: ch?.address ?? '',
    name: ch?.name ?? '',
    agent_id: ch?.agent_id ?? agents.find((a) => a.enabled)?.id ?? '',
    priority: ch?.priority ?? 0,
    enabled: ch?.enabled ?? true,
    max_per_hour: ch?.max_per_hour ?? 20,
    instructions: ch?.instructions ?? '',
  })
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const save = async () => {
    setError('')
    setSaving(true)
    try {
      if (ch) await api.updateEmailChannel(ch.id, form)
      else await api.createEmailChannel(form)
      onSaved()
      onClose()
    } catch (e) {
      setError((e as Error).message)
      setSaving(false)
    }
  }
  return (
    <Dialog title={ch ? `Edit channel: ${ch.name}` : 'New email channel'} onClose={onClose}>
      <div className="space-y-4">
        <p className="text-sm text-on-surface-variant">
          A Google Group address, e.g. events@. The hub's mailbox must be a member of the group. Email sent to it becomes a task for the agent
          below; replies in the same thread go back to the same agent.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label className={label}>Group address</label>
            <input className={fieldClass} value={form.address} placeholder="events@dp.sg" onChange={(e) => setForm({ ...form, address: e.target.value })} />
          </div>
          <div>
            <label className={label}>Name (also the Gmail label Hub/…)</label>
            <input className={fieldClass} value={form.name} placeholder="Events" onChange={(e) => setForm({ ...form, name: e.target.value })} />
          </div>
        </div>
        <div>
          <label className={label}>Agent that reads it first</label>
          <select className={fieldClass} value={form.agent_id} onChange={(e) => setForm({ ...form, agent_id: e.target.value })}>
            {agents.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
                {a.enabled ? '' : ' (disabled)'}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className={label}>Extra instructions for every email from this channel (optional)</label>
          <textarea
            rows={3}
            className={fieldClass}
            value={form.instructions}
            placeholder="e.g. Quote requests go to the invoicing app with invoicing_quote_from_email."
            onChange={(e) => setForm({ ...form, instructions: e.target.value })}
          />
        </div>
        <div className="flex flex-wrap items-end gap-4">
          <div>
            <label className={label}>Rank (0 first)</label>
            <input
              type="number"
              min={0}
              max={100}
              className={`${fieldClass} !w-24`}
              value={form.priority}
              title="When one email goes to several channels, the lowest rank handles it and hands the rest on."
              onChange={(e) => setForm({ ...form, priority: Number(e.target.value) })}
            />
          </div>
          <div>
            <label className={label}>Most tasks an hour</label>
            <input
              type="number"
              min={1}
              max={600}
              className={`${fieldClass} !w-28`}
              value={form.max_per_hour}
              onChange={(e) => setForm({ ...form, max_per_hour: Number(e.target.value) })}
            />
          </div>
          <label className="flex items-center gap-2 pb-2 text-sm">
            <input type="checkbox" checked={form.enabled} onChange={(e) => setForm({ ...form, enabled: e.target.checked })} />
            On
          </label>
        </div>
        {error && <p className="text-sm text-error">{error}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="text" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={save} disabled={saving || !form.address.trim() || !form.name.trim() || !form.agent_id}>
            {ch ? 'Save' : 'Create'}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

function ChannelRow({ ch, onChanged }: { ch: EmailChannel; onChanged: () => void }) {
  const agent = useHub((st) => st.agents.find((a) => a.id === ch.agent_id))
  const isAdmin = useHub((st) => st.auth.authenticated)
  const [editing, setEditing] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState('')
  const act = (fn: () => Promise<unknown>) => async () => {
    setError('')
    setConfirm(false)
    try {
      await fn()
      onChanged()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <li className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-2xl bg-surface px-3 py-2 ${ch.enabled ? '' : 'opacity-60'}`}>
      {agent && <AgentBadge agent={agent} size={28} />}
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">
          {ch.name} <span className="font-normal text-on-surface-variant">· {ch.address}</span>
        </div>
        <div className="truncate text-xs text-on-surface-variant">
          {ch.enabled ? `→ ${agent?.name ?? ch.agent_id} · ${ch.tasks_last_hour}/${ch.max_per_hour} this hour · rank ${ch.priority}` : 'paused'}
          {ch.last_note && ` · ${ch.last_note}`}
        </div>
        {error && <div className="text-xs text-error">{error}</div>}
      </div>
      {isAdmin && (
        <div className="flex items-center gap-0.5">
          <Button variant="text" className="!h-8 !px-2" title={ch.enabled ? 'Pause' : 'Resume'} onClick={act(() => api.updateEmailChannel(ch.id, { ...ch, enabled: !ch.enabled }))}>
            <Icon name={ch.enabled ? 'pause' : 'play_circle'} />
          </Button>
          <Button variant="text" className="!h-8 !px-2" title="Edit" onClick={() => setEditing(true)}>
            <Icon name="edit" />
          </Button>
          {confirm ? (
            <Button variant="danger" className="!h-8 !px-2" onClick={act(() => api.deleteEmailChannel(ch.id))}>
              Delete?
            </Button>
          ) : (
            <Button variant="text" className="!h-8 !px-2" title="Delete channel" onClick={() => setConfirm(true)}>
              <Icon name="delete" />
            </Button>
          )}
        </div>
      )}
      {editing && <ChannelForm ch={ch} onClose={() => setEditing(false)} onSaved={onChanged} />}
    </li>
  )
}

function Mailbox({ st, onChanged }: { st: EmailStatus; onChanged: () => void }) {
  const isAdmin = useHub((s) => s.auth.authenticated)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<void>) => {
    setMsg('')
    setBusy(true)
    try {
      await fn()
    } catch (e) {
      setMsg((e as Error).message)
    } finally {
      setBusy(false)
      onChanged()
    }
  }
  const connect = () =>
    run(async () => {
      window.location.href = (await api.connectEmail()).url
    })
  const check = () =>
    run(async () => {
      const r = await api.checkEmail()
      setMsg(r.error ? r.error : r.busy ? 'Already checking.' : `Checked ${r.checked ?? 0} email(s); ${r.tasks.length} new task(s).`)
    })
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-2xl bg-surface px-3 py-2 text-sm">
      <Icon name={st.connected ? 'mark_email_read' : 'mail_lock'} className={st.connected ? '' : 'text-on-surface-variant'} />
      <div className="min-w-0 flex-1">
        {st.connected ? (
          <>
            <span className="font-medium">{st.address || 'Connected'}</span>
            <span className="text-xs text-on-surface-variant">
              {st.last_checked_at ? ` · checked ${formatWhen(st.last_checked_at)}` : ' · not checked yet'}
            </span>
          </>
        ) : st.configured ? (
          <span>Not connected. Press Connect Google and sign in as the hub's mailbox (e.g. agents@).</span>
        ) : (
          <span>
            Not set up. Add the Google OAuth client in Settings › Email channels (redirect address <code className="text-xs">{st.redirect_uri}</code>).
          </span>
        )}
        {st.last_error && <div className="text-xs text-error">{st.last_error}</div>}
        {msg && <div className="text-xs text-on-surface-variant">{msg}</div>}
      </div>
      {isAdmin && st.configured && (
        <div className="flex items-center gap-1">
          {st.connected && (
            <Button variant="text" className="!h-8" disabled={busy} onClick={check}>
              <Icon name="refresh" /> Check now
            </Button>
          )}
          <Button variant="text" className="!h-8" disabled={busy} onClick={connect}>
            <Icon name="link" /> {st.connected ? 'Reconnect' : 'Connect Google'}
          </Button>
          {st.connected && (
            <Button variant="text" className="!h-8" disabled={busy} title="Stop reading the mailbox" onClick={() => run(async () => void (await api.disconnectEmail()))}>
              <Icon name="link_off" />
            </Button>
          )}
        </div>
      )}
    </div>
  )
}

function Recent({ items, channels }: { items: EmailLogItem[]; channels: EmailChannel[] }) {
  const tasks = useHub((s) => s.tasks)
  if (!items.length) return <p className="px-1 text-xs text-on-surface-variant">No email handled yet.</p>
  const name = (id: string | null) => channels.find((c) => c.id === id)?.name ?? ''
  return (
    <ul className="max-h-64 space-y-1 overflow-y-auto">
      {items.map((m) => (
        <li key={m.id} className="flex items-center gap-2 rounded-xl px-2 py-1 text-xs hover:bg-surface">
          <span className="w-20 shrink-0 text-on-surface-variant">{formatWhen(m.received_at ?? m.created_at)}</span>
          <span className="min-w-0 flex-1 truncate">
            <b className="font-medium">{m.subject || '(no subject)'}</b> <span className="text-on-surface-variant">· {m.sender}</span>
          </span>
          <span className={`shrink-0 ${m.outcome === 'waiting' ? 'text-error' : 'text-on-surface-variant'}`} title={m.note}>
            {name(m.channel_id) && `${name(m.channel_id)} · `}
            {OUTCOME[m.outcome]}
            {m.note && m.outcome !== 'task' && ` (${m.note})`}
          </span>
          {m.task_id && tasks[m.task_id] && (
            <span className="shrink-0 rounded-full bg-surface-container-highest px-2" title={tasks[m.task_id].title}>
              {tasks[m.task_id].status.replace('_', ' ')}
            </span>
          )}
        </li>
      ))}
    </ul>
  )
}

/** Email channels, above the board columns: Google Group addresses whose email becomes tasks. */
export function EmailChannelsPanel() {
  const isAdmin = useHub((st) => st.auth.authenticated)
  const [st, setSt] = useState<EmailStatus | null>(null)
  const [open, setOpen] = useState(false)
  const [creating, setCreating] = useState(false)
  const load = useCallback(() => {
    api.email().then(setSt, () => undefined)
  }, [])
  useEffect(() => {
    load()
    const t = setInterval(load, 30_000)
    return () => clearInterval(t)
  }, [load])
  if (!st || (!st.channels.length && !isAdmin)) return null
  const waiting = st.recent.filter((m) => m.outcome === 'waiting').length
  return (
    <section className="rounded-3xl bg-surface-container p-3">
      <button className="flex w-full items-center gap-2 px-1 text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
        <Icon name="alternate_email" className="!text-[18px]" />
        <h2 className="flex-1 text-sm font-semibold">
          Email channels
          {!st.connected && <span className="ml-2 text-xs font-normal text-on-surface-variant">not connected</span>}
          {st.last_error && <span className="ml-2 text-xs font-normal text-error">needs attention</span>}
          {waiting > 0 && <span className="ml-2 text-xs font-normal text-error">{waiting} waiting</span>}
        </h2>
        <span className="rounded-full bg-surface-container-highest px-2 text-xs tabular-nums text-on-surface-variant">{st.channels.length}</span>
        <Icon name={open ? 'expand_less' : 'expand_more'} />
      </button>
      {open && (
        <div className="mt-2 space-y-2">
          <Mailbox st={st} onChanged={load} />
          {st.channels.length ? (
            <ul className="grid gap-1.5 lg:grid-cols-2">
              {st.channels.map((c) => (
                <ChannelRow key={c.id} ch={c} onChanged={load} />
              ))}
            </ul>
          ) : (
            <p className="px-1 text-sm text-on-surface-variant">No channels yet. Add a group address like events@ and choose the agent that reads it first.</p>
          )}
          {isAdmin && (
            <Button variant="text" onClick={() => setCreating(true)}>
              <Icon name="add" /> New channel
            </Button>
          )}
          <div>
            <div className="px-1 pb-1 text-xs font-medium text-on-surface-variant">Recent email</div>
            <Recent items={st.recent} channels={st.channels} />
          </div>
        </div>
      )}
      {creating && <ChannelForm onClose={() => setCreating(false)} onSaved={load} />}
    </section>
  )
}
