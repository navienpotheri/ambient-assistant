import type { Reminder } from '../api/types'

export function ReminderCard({ reminder }: { reminder: Reminder }) {
  const due = new Date(reminder.due_at)
  return (
    <div className="card">
      <p className="card__message">{reminder.message}</p>
      <p className="card__meta">Due {due.toLocaleString()}</p>
    </div>
  )
}
