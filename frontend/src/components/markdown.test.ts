import { describe, expect, it } from 'vitest'

import { draftBody, plainText, sections } from './Markdown'

describe('plainText', () => {
  it('reads Markdown as plain text for card previews', () => {
    const md = '## Status\n\n**Not ready** yet. See [the program](https://x.example/ME1A1).\n\n| Check | Result |\n|---|---|\n| Tokens | PASS |\n\n- one\n- `two`'
    expect(plainText(md)).toBe('Status\n\nNot ready yet. See the program.\n\nCheck · Result\nTokens · PASS\n\none\ntwo')
  })
})

describe('draft replies', () => {
  it('splits each draft out, up to the next heading as big', () => {
    const md =
      '## What changed\nHeadcount up.\n\n## Draft reply to Jane\nSubject: Floor plan\n\nHi **Jane**,\n### P.S.\nThanks\n\n## Draft reply to Caterer\nHello\n\n## Needs you\nDecide the menu.'
    const parts = sections(md)
    expect(parts.map((p) => p.draft)).toEqual([false, true, true, false])
    expect(parts[1].text).toContain('### P.S.') // a smaller heading stays inside the draft
    expect(draftBody(parts[1].text)).toBe('Subject: Floor plan\n\nHi Jane,\n### P.S.\nThanks')
    expect(parts[3].text.startsWith('## Needs you')).toBe(true)
  })

  it('leaves text without drafts alone', () => {
    expect(sections('No drafts here.')).toEqual([{ text: 'No drafts here.', draft: false }])
  })
})
