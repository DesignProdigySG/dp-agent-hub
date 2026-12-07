import { useRef, useState } from 'react'

import { Dialog, fieldClass } from '../../components/Dialog'
import { Button, Icon, formatWhen } from '../../components/ui'
import { api, PROOF_TYPES, uploadProof, type TrackerProof } from '../../lib/api'
import { useTracker } from '../../store/tracker'

const PREVIEW = new Set(['image/png', 'image/jpeg', 'image/webp'])

function size(n: number) {
  return n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`
}

/** Proof for an event or one plan line: files (screenshots, signed PDFs, receipt photos) and
 * links (an email thread, a Drive file). Everyone signed in can view; the admin adds and removes. */
export function ProofPanel({
  eventId,
  planItemId,
  title,
  proofs,
  isAdmin,
  onClose,
}: {
  eventId: string
  planItemId: string | null
  title: string
  proofs: TrackerProof[]
  isAdmin: boolean
  onClose: () => void
}) {
  const [note, setNote] = useState('')
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)
  const [drag, setDrag] = useState(false)
  const [error, setError] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const refresh = () => useTracker.getState().select(eventId)

  const run = async (work: () => Promise<unknown>) => {
    setBusy(true)
    setError('')
    try {
      await work()
      await refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }
  const upload = (files: FileList | File[]) =>
    run(async () => {
      for (const f of Array.from(files)) await uploadProof(eventId, f, planItemId ?? '', note)
      setNote('')
    })
  const addLink = () =>
    run(async () => {
      await api.addProofLink(eventId, { url: url.trim(), note, plan_item_id: planItemId ?? '' })
      setUrl('')
      setNote('')
    })

  return (
    <Dialog title={`Proof: ${title}`} onClose={onClose}>
      <div className="space-y-4">
        {proofs.length ? (
          <ul className="space-y-2">
            {proofs.map((p) => {
              const href = p.kind === 'link' ? p.url : `/api/tracker/proof/${p.id}`
              return (
                <li key={p.id} className="flex items-start gap-3 rounded-2xl bg-surface px-3 py-2 text-sm">
                  {p.kind === 'file' && PREVIEW.has(p.mime) ? (
                    <a href={href} target="_blank" rel="noreferrer" className="shrink-0">
                      <img src={href} alt={p.filename} className="h-14 w-14 rounded-lg object-cover" />
                    </a>
                  ) : (
                    <Icon name={p.kind === 'link' ? 'link' : p.mime === 'application/pdf' ? 'picture_as_pdf' : 'description'} />
                  )}
                  <div className="min-w-0 flex-1">
                    <a href={href} target="_blank" rel="noreferrer noopener" className="block truncate font-medium underline">
                      {p.kind === 'link' ? p.url : p.filename}
                    </a>
                    {p.note && <p className="text-on-surface">{p.note}</p>}
                    <p className="text-xs text-on-surface-variant">
                      {[formatWhen(p.created_at), p.kind === 'file' && size(p.size), p.added_by !== 'person' && `from ${p.added_by}`].filter(Boolean).join(' · ')}
                    </p>
                  </div>
                  {isAdmin && (
                    <Button variant="text" className="!h-7 !px-2" title="Remove (logged)" disabled={busy} onClick={() => run(() => api.removeProof(p.id))}>
                      <Icon name="delete" />
                    </Button>
                  )}
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="text-sm text-on-surface-variant">No proof yet.</p>
        )}

        {isAdmin && (
          <>
            <div>
              <label className="mb-1.5 block text-xs font-medium text-on-surface-variant">Note (optional, for what you add next)</label>
              <input className={fieldClass} value={note} maxLength={300} placeholder="e.g. Signed booking form" onChange={(e) => setNote(e.target.value)} />
            </div>
            <div
              className={`rounded-2xl border-2 border-dashed px-4 py-5 text-center text-sm ${drag ? 'border-primary bg-primary-container/30' : 'border-outline-variant'}`}
              onDragOver={(e) => {
                e.preventDefault()
                setDrag(true)
              }}
              onDragLeave={() => setDrag(false)}
              onDrop={(e) => {
                e.preventDefault()
                setDrag(false)
                if (e.dataTransfer.files.length) upload(e.dataTransfer.files)
              }}
            >
              <p>Drop screenshots, PDFs or receipt photos here</p>
              <p className="text-xs text-on-surface-variant">Images, PDF, Word, Excel, .eml or .txt, up to 15 MB each</p>
              <Button variant="tonal" className="mt-2" disabled={busy} onClick={() => input.current?.click()}>
                <Icon name="upload" /> Choose files
              </Button>
              <input
                ref={input}
                type="file"
                multiple
                accept={PROOF_TYPES}
                className="hidden"
                onChange={(e) => {
                  if (e.target.files?.length) upload(e.target.files)
                  e.target.value = ''
                }}
              />
            </div>
            <div className="flex gap-2">
              <input className={fieldClass} value={url} placeholder="https://mail.google.com/… (email thread or file link)" onChange={(e) => setUrl(e.target.value)} />
              <Button variant="tonal" disabled={busy || !/^https:\/\/\S+$/.test(url.trim())} onClick={addLink}>
                <Icon name="add_link" /> Add link
              </Button>
            </div>
          </>
        )}
        {error && <p className="text-sm text-error">{error}</p>}
        <div className="flex justify-end">
          <Button variant="text" onClick={onClose}>
            Done
          </Button>
        </div>
      </div>
    </Dialog>
  )
}
