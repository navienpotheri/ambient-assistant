import type { Nudge } from '../api/types'

export function NudgeCard({ nudge, onDismiss }: { nudge: Nudge; onDismiss: (id: number) => void }) {
  return (
    <div className="card">
      <p className="card__message">{nudge.message}</p>
      {nudge.evidence && <p className="card__meta">{nudge.evidence}</p>}
      <button className="card__dismiss" onClick={() => onDismiss(nudge.id)}>
        Dismiss
      </button>
    </div>
  )
}
