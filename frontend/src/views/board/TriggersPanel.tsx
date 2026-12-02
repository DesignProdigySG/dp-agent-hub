import { useEffect, useState } from 'react'

import { AgentBadge } from '../../components/AgentBadge'
import { Dialog, fieldClass } from '../../components/Dialog'
import { Button, Icon, formatWhen } from '../../components/ui'
import { api, type Trigger, type TriggerIn } from '../../lib/api'
import { useHub } from '../../store/hub'
import { useTriggers } from '../../store/triggers'

const label = 'mb-1.5 block text-xs font-medium text-on-surface-variant'

function hookUrl(t: Trigger) {
  return `${window.location.origin}${t.path}`
}

function CopyLine({ text, label: name }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      /* clipboard blocked: the text is still selectable */
    }
  }
  return (
    <div>
      <div className={label}>{name}</div>
      <div className="flex items-start gap-2">
        <code className="min-w-0 flex-1 select-all break-all rounded-xl bg-surface px-3 py-2 text-xs">{text}</code>
        <Button variant="text" className="!h-8 !px-2" title={`Copy ${name.toLowerCase()}`} onClick={copy}>
          <Icon name={copied ? 'check' : 'content_copy'} />
        </Button>
      </div>
    </div>
  )
}

/** Shown once, right after a secret is made: the hub keeps only its hash. */
function SecretDialog({ t, onClose }: { t: Trigger; onClose: () => void }) {
  const url = hookUrl(t)
  const curl = `curl -X POST ${url} \\\n  -H "Content-Type: application/json" \\\n  -H "X-Hub-Secret: ${t.secret}" \\\n  -H "Idempotency-Key: some-unique-id" \\\n  -d '{"example": "data for the agent"}'`
  return (
    <Dialog title={`Connect: ${t.title}`} onClose={onClose} wide>
      <div className="space-y-4 text-sm">
        <p className="rounded-xl bg-error-container px-3 py-2 text-on-surface">
          <b>Copy the secret now.</b> The hub won't show it again. Keep it in the other app's settings or a password manager, never in
          code, chat or email. If it leaks, make a new one.
        </p>
        <CopyLine label="Address" text={url} />
        <CopyLine label="Secret (send it as the X-Hub-Secret header)" text={t.secret ?? ''} />
        <CopyLine label="Example call" text={curl} />
        <p className="text-xs text-on-surface-variant">
          Send JSON. Each call starts a task for the agent, with the JSON attached as data. Give each event its own Idempotency-Key so a
          retry doesn't start a second task. Other apps can only reach this address if the hub is reachable from where they run.
        </p>
        <div className="flex justify-end">
          <Button onClick={onClose}>Done</Button>
        </div>
      </div>
    </Dialog>
  )
}

function TriggerForm({ t, onClose, onSecret }: { t?: Trigger; onClose: () => void; onSecret: (t: Trigger) => void }) {
  const agents = useHub((s) => s.agents)
  const [form, setForm] = useState<TriggerIn>({
    agent_id: t?.agent_id ?? agents.find((a) => a.enabled)?.id ?? '',
    title: t?.title ?? '',
    description: t?.description ?? '',
    max_per_hour: t?.max_per_hour ?? 20,
    enabled: t?.enabled ?? true,
  })
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const save = async () => {
    setError('')
    setSaving(true)
    try {
      if (t) {
        await api.updateTrigger(t.id, form)
      } else {
        onSecret(await api.createTrigger(form))
      }
      await useTriggers.getState().load()
      onClose()
    } catch (e) {
      setError((e as Error).message)
      setSaving(false)
    }
  }
  return (
    <Dialog title={t ? `Edit trigger: ${t.title}` : 'New trigger'} onClose={onClose}>
      <div className="space-y-4">
        <p className="text-sm text-on-surface-variant">
          Another app calls this trigger's address to start an agent, for example when an invoice becomes overdue.
        </p>
        <div>
          <label className={label}>Agent</label>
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
          <label className={label}>Task title</label>
          <input className={fieldClass} value={form.title} placeholder="e.g. Deposit overdue" onChange={(e) => setForm({ ...form, title: e.target.value })} />
        </div>
        <div>
          <label className={label}>What the agent should do with the data it's sent</label>
          <textarea
            rows={4}
            className={fieldClass}
            value={form.description}
            placeholder="e.g. Draft a polite reminder email for this invoice."
            onChange={(e) => setForm({ ...form, description: e.target.value })}
          />
        </div>
        <div className="flex flex-wrap items-end gap-4">
          <div>
            <label className={label}>Most calls an hour</label>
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
          <Button onClick={save} disabled={saving || !form.title.trim() || !form.agent_id}>
            {t ? 'Save' : 'Create'}
          </Button>
        </div>
      </div>
    </Dialog>
  )
}

function TestDialog({ t, onClose }: { t: Trigger; onClose: () => void }) {
  const [sample, setSample] = useState('{\n  "example": "data for the agent"\n}')
  const [result, setResult] = useState('')
  const [error, setError] = useState('')
  const send = async () => {
    setError('')
    let data: unknown
    try {
      data = JSON.parse(sample || '{}')
    } catch {
      return setError('The sample must be valid JSON')
    }
    try {
      await api.testTrigger(t.id, data)
      await useTriggers.getState().load()
      setResult('Sent. The task is on the board.')
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <Dialog title={`Test: ${t.title}`} onClose={onClose}>
      <div className="space-y-4">
        <p className="text-sm text-on-surface-variant">Starts the task as if another app had called the trigger with this data.</p>
        <textarea rows={8} spellCheck={false} className={`${fieldClass} font-mono`} value={sample} onChange={(e) => setSample(e.target.value)} />
        {error && <p className="text-sm text-error">{error}</p>}
        {result && <p className="text-sm">{result}</p>}
        <div className="flex justify-end gap-2">
          <Button variant="text" onClick={onClose}>
            Close
          </Button>
          <Button onClick={send}>Send test</Button>
        </div>
      </div>
    </Dialog>
  )
}

function Row({ t, onSecret }: { t: Trigger; onSecret: (t: Trigger) => void }) {
  const agent = useHub((st) => st.agents.find((a) => a.id === t.agent_id))
  const last = useHub((st) => (t.last_task_id ? st.tasks[t.last_task_id] : undefined))
  const isAdmin = useHub((st) => st.auth.authenticated)
  const [dialog, setDialog] = useState<'' | 'edit' | 'test'>('')
  const [confirm, setConfirm] = useState<'' | 'delete' | 'secret'>('')
  const [error, setError] = useState('')
  const act = (fn: () => Promise<unknown>) => async () => {
    setError('')
    setConfirm('')
    try {
      await fn()
      await useTriggers.getState().load()
    } catch (e) {
      setError((e as Error).message)
    }
  }
  return (
    <li className={`flex flex-wrap items-center gap-x-3 gap-y-1 rounded-2xl bg-surface px-3 py-2 ${t.enabled ? '' : 'opacity-60'}`}>
      {agent && <AgentBadge agent={agent} size={28} />}
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">{t.title}</div>
        <div className="truncate text-xs text-on-surface-variant">
          {t.enabled ? `${t.calls_last_hour}/${t.max_per_hour} calls this hour` : 'paused'}
          {t.last_fired_at && ` · last call ${formatWhen(t.last_fired_at)}`}
          {last && ` (${last.status.replace('_', ' ')})`}
          {t.last_note && ` · ${t.last_note}`}
        </div>
        {error && <div className="text-xs text-error">{error}</div>}
      </div>
      {isAdmin && (
        <div className="flex items-center gap-0.5">
          <Button variant="text" className="!h-8 !px-2" title={t.enabled ? 'Pause' : 'Resume'} onClick={act(() => api.updateTrigger(t.id, { ...t, enabled: !t.enabled }))}>
            <Icon name={t.enabled ? 'pause' : 'play_circle'} />
          </Button>
          <Button variant="text" className="!h-8 !px-2" title="Send a test" onClick={() => setDialog('test')}>
            <Icon name="science" />
          </Button>
          <Button variant="text" className="!h-8 !px-2" title="Edit" onClick={() => setDialog('edit')}>
            <Icon name="edit" />
          </Button>
          {confirm === 'secret' ? (
            <Button variant="danger" className="!h-8 !px-2" onClick={act(async () => onSecret(await api.newTriggerSecret(t.id)))}>
              New secret?
            </Button>
          ) : (
            <Button variant="text" className="!h-8 !px-2" title="Make a new secret (the old one stops working)" onClick={() => setConfirm('secret')}>
              <Icon name="key" />
            </Button>
          )}
          {confirm === 'delete' ? (
            <Button variant="danger" className="!h-8 !px-2" onClick={act(() => api.deleteTrigger(t.id))}>
              Delete?
            </Button>
          ) : (
            <Button variant="text" className="!h-8 !px-2" title="Delete trigger" onClick={() => setConfirm('delete')}>
              <Icon name="delete" />
            </Button>
          )}
        </div>
      )}
      {dialog === 'edit' && <TriggerForm t={t} onClose={() => setDialog('')} onSecret={onSecret} />}
      {dialog === 'test' && <TestDialog t={t} onClose={() => setDialog('')} />}
    </li>
  )
}

/** Webhook triggers, above the board columns: other apps start agents through these. */
export function TriggersPanel() {
  const { items, loaded, load } = useTriggers()
  const isAdmin = useHub((st) => st.auth.authenticated)
  const [open, setOpen] = useState(false)
  const [creating, setCreating] = useState(false)
  const [secretFor, setSecretFor] = useState<Trigger | null>(null)
  useEffect(() => {
    load()
    const t = setInterval(load, 30_000)
    return () => clearInterval(t)
  }, [load])
  if (!loaded || (!items.length && !isAdmin)) return null
  return (
    <section className="rounded-3xl bg-surface-container p-3">
      <div className="flex items-center gap-2">
        <button className="flex flex-1 items-center gap-2 px-1 text-left" onClick={() => setOpen(!open)} aria-expanded={open}>
          <Icon name="webhook" className="!text-[18px]" />
          <h2 className="flex-1 text-sm font-semibold">Triggers</h2>
          <span className="rounded-full bg-surface-container-highest px-2 text-xs tabular-nums text-on-surface-variant">{items.length}</span>
          <Icon name={open ? 'expand_less' : 'expand_more'} />
        </button>
      </div>
      {open && (
        <div className="mt-2 space-y-2">
          {items.length ? (
            <ul className="grid gap-1.5 lg:grid-cols-2">
              {items.map((t) => (
                <Row key={t.id} t={t} onSecret={setSecretFor} />
              ))}
            </ul>
          ) : (
            <p className="px-1 text-sm text-on-surface-variant">No triggers yet. A trigger lets another app start an agent, for example when an invoice becomes overdue.</p>
          )}
          {isAdmin && (
            <Button variant="text" onClick={() => setCreating(true)}>
              <Icon name="add" /> New trigger
            </Button>
          )}
        </div>
      )}
      {creating && <TriggerForm onClose={() => setCreating(false)} onSecret={setSecretFor} />}
      {secretFor && <SecretDialog t={secretFor} onClose={() => setSecretFor(null)} />}
    </section>
  )
}
