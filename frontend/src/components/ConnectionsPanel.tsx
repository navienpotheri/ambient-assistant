import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { Connection } from '../api/types'
import { ConnectionCard } from './ConnectionCard'
import { SlackConnectionCard } from './SlackConnectionCard'

export function ConnectionsPanel() {
  const [connections, setConnections] = useState<Connection[]>([])

  useEffect(() => {
    function load() {
      api.connections().then((res) => setConnections(res.connections))
    }
    load()
    // Connections change rarely - refetch when the user comes back to the tab
    // rather than polling on an interval.
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) load()
    })
  }, [])

  const googleAccounts = connections.filter(
    (c): c is Extract<Connection, { provider: 'google' }> => c.provider === 'google',
  )
  const slackAccounts = connections.filter(
    (c): c is Extract<Connection, { provider: 'slack' }> => c.provider === 'slack',
  )

  return (
    <section className="panel connections-panel">
      <h2 className="panel__title">Connections</h2>
      {googleAccounts.length === 0 && <p className="panel__empty">No Google account connected yet.</p>}
      {googleAccounts.map((c) => (
        <ConnectionCard key={c.account_email} connection={c} />
      ))}
      <a className="connections-panel__connect" href="/oauth/google/start">
        + Connect another Google account
      </a>
      {slackAccounts.map((c) => (
        <SlackConnectionCard key={c.team_id} connection={c} />
      ))}
      <a className="connections-panel__connect" href="/oauth/slack/start">
        + Connect Slack
      </a>
    </section>
  )
}
