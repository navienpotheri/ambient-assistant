import { useCallback, useState } from 'react'
import { api } from '../api/client'
import type { Nudge, Reminder } from '../api/types'
import { usePolling } from '../hooks/usePolling'
import { NudgeCard } from './NudgeCard'
import { ReminderCard } from './ReminderCard'

const POLL_INTERVAL_MS = 30_000

export function ProactivityPanel() {
  const [nudges, setNudges] = useState<Nudge[]>([])
  const [reminders, setReminders] = useState<Reminder[]>([])

  const refresh = useCallback(() => {
    api.nudges().then((res) => setNudges(res.nudges))
    api.reminders().then((res) => setReminders(res.reminders))
  }, [])

  usePolling(refresh, POLL_INTERVAL_MS)

  async function handleDismiss(id: number) {
    setNudges((prev) => prev.filter((n) => n.id !== id)) // optimistic
    try {
      await api.dismissNudge(id)
    } catch {
      refresh() // reconcile if the dismiss actually failed
    }
  }

  return (
    <section className="panel proactivity-panel">
      <h2 className="panel__title">Proactivity</h2>
      {nudges.length === 0 && reminders.length === 0 && (
        <p className="panel__empty">Nothing pending right now.</p>
      )}
      {nudges.map((n) => (
        <NudgeCard key={n.id} nudge={n} onDismiss={handleDismiss} />
      ))}
      {reminders.map((r) => (
        <ReminderCard key={r.id} reminder={r} />
      ))}
    </section>
  )
}
