import { useEffect, useRef } from 'react'

/** Calls `fn` immediately, then every `intervalMs` - paused while the tab is hidden,
 * since nudges/reminders come from a periodic sweep, not real-time, so there's nothing
 * to gain by polling a backgrounded tab. */
export function usePolling(fn: () => void, intervalMs: number) {
  const fnRef = useRef(fn)
  fnRef.current = fn

  useEffect(() => {
    fnRef.current()
    const id = setInterval(() => {
      if (!document.hidden) fnRef.current()
    }, intervalMs)
    return () => clearInterval(id)
  }, [intervalMs])
}
