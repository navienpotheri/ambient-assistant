export interface ChatMessage {
  id: number
  role: 'user' | 'assistant'
  text: string
  channel: string
  created_at: string
}

export interface Nudge {
  id: number
  kind: string
  disposition: 'nudge' | 'digest'
  message: string
  evidence: string
  value: number
  status: string
  created_at: string
}

export interface Reminder {
  id: number
  message: string
  due_at: string
  status: string
  created_at: string
}

export interface GoogleConnection {
  provider: 'google'
  account_email: string
  scopes: string[]
  last_gmail_sync_at: string | null
  last_calendar_sync_at: string | null
}

export interface SlackConnection {
  provider: 'slack'
  team_id: string
  team_name: string
}

export type Connection = GoogleConnection | SlackConnection
