import { create } from 'zustand'

import { api, type TrackerEvent, type TrackerSnapshot } from '../lib/api'

/** Where the Events page is: all clients, one client's events, one event, or the vendors. */
export type EventsLevel = 'clients' | 'events' | 'event' | 'vendors'

/** Events group by the invoicing app's client when linked, else by the typed name. */
export const clientKey = (e: Pick<TrackerEvent, 'client' | 'client_id'>) =>
  e.client_id ? `id:${e.client_id}` : `name:${e.client.trim().toLowerCase()}`

interface TrackerState {
  events: TrackerEvent[]
  loaded: boolean
  level: EventsLevel
  /** The client group being looked at (a clientKey). */
  client: string | null
  selected: string | null
  snapshot: TrackerSnapshot | null
  error: string
  load: () => Promise<void>
  /** Open one event (from a tile, or the Calendar). */
  select: (id: string) => Promise<void>
  goClients: () => void
  goClient: (key: string) => void
  goVendors: () => void
}

/** The event tracker (fetched over REST; the Events view refreshes it every 30 seconds). */
export const useTracker = create<TrackerState>()((set, get) => ({
  events: [],
  loaded: false,
  level: 'clients',
  client: null,
  selected: null,
  snapshot: null,
  error: '',
  load: async () => {
    try {
      const events = await api.trackerEvents()
      const { level, selected } = get()
      if (level === 'event' && selected) {
        if (!events.some((e) => e.id === selected)) {
          set({ events, level: 'clients', selected: null, snapshot: null, loaded: true, error: '' })
          return
        }
        set({ events, snapshot: await api.trackerEvent(selected), loaded: true, error: '' })
      } else {
        set({ events, loaded: true, error: '' })
      }
    } catch (e) {
      set({ loaded: true, error: (e as Error).message })
    }
  },
  select: async (id) => {
    const known = get().events.find((e) => e.id === id)
    set({
      level: 'event',
      selected: id,
      ...(get().snapshot?.event.id === id ? {} : { snapshot: null }),
      ...(known ? { client: clientKey(known) } : {}),
    })
    try {
      const snapshot = await api.trackerEvent(id)
      if (get().selected === id) set({ snapshot, client: clientKey(snapshot.event), error: '' })
    } catch (e) {
      set({ error: (e as Error).message })
    }
  },
  goClients: () => set({ level: 'clients', client: null, selected: null, snapshot: null }),
  goClient: (key) => set({ level: 'events', client: key, selected: null, snapshot: null }),
  goVendors: () => set({ level: 'vendors', selected: null, snapshot: null }),
}))
