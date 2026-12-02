/**
 * Agents write Markdown (headings, lists, tables, links to Marketo); this renders it, styled
 * for the hub. No raw HTML: react-markdown skips it, and its default URL check drops unsafe
 * links (javascript: and the like). Links open in a new tab.
 */
import { useState } from 'react'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'

import { Icon } from './ui'

const components: Components = {
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-baseline gap-0.5 text-primary underline-offset-2 hover:underline">
      {children}
      {href?.includes('marketo') && <Icon name="open_in_new" className="!text-[12px]" />}
    </a>
  ),
  h1: ({ children }) => <h3 className="mb-1 mt-3 text-base font-semibold first:mt-0">{children}</h3>,
  h2: ({ children }) => <h4 className="mb-1 mt-3 text-sm font-semibold first:mt-0">{children}</h4>,
  h3: ({ children }) => <h5 className="mb-1 mt-2 text-sm font-semibold first:mt-0">{children}</h5>,
  p: ({ children }) => <p className="my-1.5 first:mt-0 last:mb-0">{children}</p>,
  ul: ({ children }) => <ul className="my-1.5 list-disc space-y-0.5 pl-5">{children}</ul>,
  ol: ({ children }) => <ol className="my-1.5 list-decimal space-y-0.5 pl-5">{children}</ol>,
  code: ({ children }) => <code className="rounded bg-surface-container-highest px-1 py-0.5 text-[0.85em]">{children}</code>,
  pre: ({ children }) => <pre className="my-2 overflow-x-auto rounded-xl bg-surface-container-highest p-2 text-xs">{children}</pre>,
  blockquote: ({ children }) => <blockquote className="my-2 border-l-2 border-outline-variant pl-3 text-on-surface-variant">{children}</blockquote>,
  hr: () => <hr className="my-3 border-outline-variant" />,
  table: ({ children }) => (
    <div className="my-2 overflow-x-auto rounded-xl border border-outline-variant">
      <table className="w-full text-left text-xs">{children}</table>
    </div>
  ),
  thead: ({ children }) => <thead className="bg-surface-container-highest">{children}</thead>,
  th: ({ children }) => <th className="px-2 py-1.5 font-medium">{children}</th>,
  td: ({ children }) => <td className="border-t border-outline-variant px-2 py-1 align-top">{children}</td>,
}

function Md({ text }: { text: string }) {
  return (
    <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
      {text}
    </ReactMarkdown>
  )
}

// "## Draft reply to Jane" (any heading level): a draft a person copies into their email
const DRAFT = /^#{1,4}\s+draft\b.*$/gim

/** Split around draft headings: [{text, draft}], where a draft runs to the next heading as big. */
export function sections(text: string): { text: string; draft: boolean }[] {
  const starts = [...text.matchAll(DRAFT)].map((m) => m.index ?? 0)
  if (!starts.length) return [{ text, draft: false }]
  const out: { text: string; draft: boolean }[] = []
  if (starts[0] > 0) out.push({ text: text.slice(0, starts[0]), draft: false })
  starts.forEach((start, i) => {
    const level = text.slice(start).match(/^#+/)?.[0].length ?? 2
    const rest = text.slice(start, starts[i + 1] ?? text.length)
    // the draft ends at the next heading of the same or a higher level
    const end = [...rest.matchAll(/^#{1,6}\s/gm)].find((m) => (m.index ?? 0) > 0 && m[0].trim().length <= level)?.index
    out.push({ text: end ? rest.slice(0, end) : rest, draft: true })
    if (end) out.push({ text: rest.slice(end), draft: false })
  })
  return out
}

export function draftBody(text: string) {
  return text
    .replace(/^#{1,6}\s.*\n?/, '')
    .replace(/(\*\*|__)(.+?)\1/g, '$2')
    .trim()
}

function Draft({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  const copy = () =>
    navigator.clipboard
      .writeText(draftBody(text))
      .then(() => {
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      })
      .catch(() => undefined)
  return (
    <div className="relative my-2 rounded-xl border border-outline-variant p-3 pr-12">
      <button onClick={copy} title="Copy this draft" className="absolute right-2 top-2 rounded-full p-1.5 text-primary hover:bg-primary/10">
        <Icon name={copied ? 'check' : 'content_copy'} className="!text-[18px]" />
      </button>
      <Md text={text} />
    </div>
  )
}

export function Markdown({ text, className = '' }: { text: string; className?: string }) {
  return (
    <div className={`min-w-0 break-words ${className}`}>
      {sections(text).map((s, i) => (s.draft ? <Draft key={i} text={s.text} /> : <Md key={i} text={s.text} />))}
    </div>
  )
}

/** Markdown as plain text, for one-line or clamped previews (cards, lists). */
export function plainText(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' ')
    .split('\n')
    .filter((line) => !/^\s*\|?[\s:|-]+\|[\s:|-]*$/.test(line)) // table rule lines
    .map((line) =>
      /^\s*\|.*\|\s*$/.test(line)
        ? line.trim().slice(1, -1).split('|').map((c) => c.trim()).join(' · ') // a table row
        : line.replace(/^\s{0,3}(#{1,6}\s+|>\s?|[-*+]\s+|\d+\.\s+)/, ''),
    )
    .join('\n')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/(\*\*|__|\*|_|`)(.+?)\1/g, '$2')
    .replace(/[ \t]+/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}
