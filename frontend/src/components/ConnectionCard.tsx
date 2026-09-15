import type { GoogleConnection } from '../api/types'

function timeAgo(iso: string | null): string {
  if (!iso) return 'never'
  const diffMs = Date.now() - new Date(iso).getTime()
  const mins = Math.round(diffMs / 60_000)
  if (mins < 60) return `${mins}m ago`
  const hours = Math.round(mins / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.round(hours / 24)}d ago`
}

export function ConnectionCard({ connection }: { connection: GoogleConnection }) {
  const healthy =
    connection.last_gmail_sync_at &&
    Date.now() - new Date(connection.last_gmail_sync_at).getTime() < 24 * 60 * 60 * 1000

  return (
    <div className="card">
      <div className="card__header">
        <span className={`dot ${healthy ? 'dot--ok' : 'dot--stale'}`} />
        <p className="card__message">{connection.account_email}</p>
      </div>
      <p className="card__meta">Gmail synced {timeAgo(connection.last_gmail_sync_at)}</p>
      <p className="card__meta">Calendar synced {timeAgo(connection.last_calendar_sync_at)}</p>
    </div>
  )
}
