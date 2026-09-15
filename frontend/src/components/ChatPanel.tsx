import { useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import type { ChatMessage as ChatMessageType } from '../api/types'
import { ChatComposer } from './ChatComposer'
import { ChatMessage } from './ChatMessage'

let tempId = -1 // negative ids for optimistic rows, never collide with real DB ids

export function ChatPanel() {
  const [messages, setMessages] = useState<ChatMessageType[]>([])
  const [sending, setSending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    api.chatHistory().then((res) => setMessages(res.messages))
  }, [])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  async function handleSend(text: string) {
    setError(null)
    const optimistic: ChatMessageType = {
      id: tempId--,
      role: 'user',
      text,
      channel: 'web',
      created_at: new Date().toISOString(),
    }
    setMessages((prev) => [...prev, optimistic])
    setSending(true)
    try {
      const { reply } = await api.sendChat(text)
      setMessages((prev) => [
        ...prev,
        { id: tempId--, role: 'assistant', text: reply, channel: 'web', created_at: new Date().toISOString() },
      ])
    } catch {
      setError('That message failed to send - try again.')
    } finally {
      setSending(false)
    }
  }

  return (
    <section className="panel chat-panel">
      <h2 className="panel__title">Chat</h2>
      <div className="chat-panel__messages">
        {messages.map((m) => (
          <ChatMessage key={m.id} message={m} />
        ))}
        <div ref={bottomRef} />
      </div>
      {error && <p className="chat-panel__error">{error}</p>}
      <ChatComposer onSend={handleSend} disabled={sending} />
    </section>
  )
}
