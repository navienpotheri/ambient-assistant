import type { ChatMessage, Connection, Nudge, Reminder } from './types'

// The session cookie is httponly and same-origin - the browser attaches it to every
// fetch below automatically. This client never reads or stores a token itself.
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  })
  if (res.status === 401) {
    // Session expired or was revoked - there's no client-side refresh to attempt.
    window.location.href = '/'
    throw new Error('not signed in')
  }
  if (!res.ok) {
    throw new Error(`${path} failed: ${res.status}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  me: () => request<{ email: string | null }>('/api/me'),

  chatHistory: (limit = 50) =>
    request<{ messages: ChatMessage[] }>(`/api/chat/history?limit=${limit}`),

  sendChat: (text: string) =>
    request<{ reply: string }>('/api/chat/send', {
      method: 'POST',
      body: JSON.stringify({ text }),
    }),

  nudges: () => request<{ nudges: Nudge[] }>('/api/nudges'),

  dismissNudge: (id: number) =>
    request<{ id: number; status: string }>(`/api/nudges/${id}/dismiss`, { method: 'POST' }),

  reminders: () => request<{ reminders: Reminder[] }>('/api/reminders'),

  createReminder: (message: string, dueAt: string) =>
    request<{ id: number; message: string; due_at: string }>('/api/reminders', {
      method: 'POST',
      body: JSON.stringify({ message, due_at: dueAt }),
    }),

  connections: () => request<{ connections: Connection[] }>('/api/connections'),
}
