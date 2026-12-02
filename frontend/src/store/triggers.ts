import { create } from 'zustand'

import { api, type Trigger } from '../lib/api'

/** Webhook triggers (fetched over REST; not part of the live WebSocket snapshot). */
export const useTriggers = create<{ items: Trigger[]; loaded: boolean; load: () => Promise<void> }>()((set) => ({
  items: [],
  loaded: false,
  load: async () => {
    try {
      set({ items: await api.triggers(), loaded: true })
    } catch {
      set({ loaded: true })
    }
  },
}))
