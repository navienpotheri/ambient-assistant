import type { SlackConnection } from '../api/types'

export function SlackConnectionCard({ connection }: { connection: SlackConnection }) {
  return (
    <div className="card">
      <div className="card__header">
        <span className="dot dot--ok" />
        <p className="card__message">{connection.team_name || connection.team_id}</p>
      </div>
      <p className="card__meta">Slack workspace connected</p>
    </div>
  )
}
