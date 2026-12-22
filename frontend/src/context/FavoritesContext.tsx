import {
  createContext,
  useContext,
  useState,
  useEffect,
  useCallback,
  useMemo,
  useRef,
  type ReactNode,
} from 'react'
import api, { type Schema } from '../api'

export type FavoriteItem = Schema<'FavoritesResponse'>['items'][number]

export interface FavoritesContextValue {
  isFavorite: (type: string, id: string) => boolean
  toggleFavorite: (type: string, id: string) => Promise<void>
  items: FavoriteItem[]
  /** Re-fetch, after a change made elsewhere - a merge moving favorites (issue #589). */
  reload: () => void
}

const FavoritesContext = createContext<FavoritesContextValue | null>(null)

// How fresh the list must be for a return to the tab to skip refetching it. The
// favorites only change elsewhere when they are changed in another tab or on
// another device, and refetching them on every tab switch cost a request each
// time - a slow one on a large library.
export const FOCUS_RELOAD_INTERVAL_MS = 60_000

export function FavoritesProvider({ children }: { children: ReactNode }) {
  const [favorites, setFavorites] = useState<Set<string>>(new Set()) // Set of "type:id" keys
  const [items, setItems] = useState<FavoriteItem[]>([]) // enriched items for FavoritesView

  // When the list last arrived, and how many fetches are under way (a counter,
  // since a favorite added during a fetch starts another): a return to the tab
  // refetches only when the list is older than the interval and nothing is
  // already fetching it. A failed fetch leaves the time alone, so the next
  // return tries again.
  const loadedAt = useRef<number | null>(null)
  const loading = useRef(0)

  const reload = useCallback(() => {
    loading.current += 1
    api
      .get('/favorites')
      .then((data: Schema<'FavoritesResponse'>) => {
        loadedAt.current = Date.now()
        setFavorites(new Set(data.favorites.map((f) => `${f.item_type}:${f.item_id}`)))
        setItems(data.items || [])
      })
      .catch(() => {})
      .finally(() => {
        loading.current -= 1
      })
  }, [])

  useEffect(() => {
    reload()
    const onVisible = () => {
      if (document.visibilityState !== 'visible' || loading.current > 0) return
      const fresh =
        loadedAt.current !== null && Date.now() - loadedAt.current < FOCUS_RELOAD_INTERVAL_MS
      if (!fresh) reload()
    }
    document.addEventListener('visibilitychange', onVisible)
    return () => document.removeEventListener('visibilitychange', onVisible)
  }, [reload])

  const isFavorite = useCallback(
    (type: string, id: string) => favorites.has(`${type}:${id}`),
    [favorites]
  )

  const toggleFavorite = useCallback(
    async (type: string, id: string) => {
      const key = `${type}:${id}`
      if (favorites.has(key)) {
        await api.delete(`/favorites/${type}/${id}`)
        setFavorites((prev) => {
          const next = new Set(prev)
          next.delete(key)
          return next
        })
        setItems((prev) => prev.filter((i) => !(i.item_type === type && i.item_id === id)))
      } else {
        await api.post('/favorites', { item_type: type, item_id: id })
        setFavorites((prev) => new Set([...prev, key]))
        reload() // re-fetch to get the enriched item data
      }
    },
    [favorites, reload]
  )

  // Memoised: App re-renders on every navigation, and a fresh value would
  // re-render every favorite star with it.
  const value = useMemo<FavoritesContextValue>(
    () => ({ isFavorite, toggleFavorite, items, reload }),
    [isFavorite, toggleFavorite, items, reload]
  )

  return <FavoritesContext.Provider value={value}>{children}</FavoritesContext.Provider>
}

// Read outside a provider only by tests that mock this hook, so a missing
// provider is a programming error rather than a state to handle.
export const useFavorites = () => useContext(FavoritesContext) as FavoritesContextValue
