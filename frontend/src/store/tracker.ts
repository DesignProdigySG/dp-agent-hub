import { create } from 'zustand'

import { api, type TrackerEvent, type TrackerSnapshot } from '../lib/api'

interface TrackerState {
  events: TrackerEvent[]
  loaded: boolean
  selected: string | null
  snapshot: TrackerSnapshot | null
  error: string
  load: () => Promise<void>
  select: (id: string) => Promise<void>
}

/** The event tracker (fetched over REST; the Events view refreshes it every 30 seconds). */
export const useTracker = create<TrackerState>()((set, get) => ({
  events: [],
  loaded: false,
  selected: null,
  snapshot: null,
  error: '',
  load: async () => {
    try {
      const events = await api.trackerEvents()
      const keep = get().selected
      const selected = keep && events.some((e) => e.id === keep) ? keep : (events[0]?.id ?? null)
      const snapshot = selected ? await api.trackerEvent(selected) : null
      set({ events, selected, snapshot, loaded: true, error: '' })
    } catch (e) {
      set({ loaded: true, error: (e as Error).message })
    }
  },
  select: async (id) => {
    set({ selected: id })
    try {
      set({ snapshot: await api.trackerEvent(id), error: '' })
    } catch (e) {
      set({ error: (e as Error).message })
    }
  },
}))
