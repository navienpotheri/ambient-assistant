import { useState } from 'react'

export function ChatComposer({
  onSend,
  disabled,
}: {
  onSend: (text: string) => void
  disabled: boolean
}) {
  const [text, setText] = useState('')

  function submit(e: React.FormEvent) {
    e.preventDefault()
    const trimmed = text.trim()
    if (!trimmed || disabled) return
    onSend(trimmed)
    setText('')
  }

  return (
    <form className="chat-composer" onSubmit={submit}>
      <input
        className="chat-composer__input"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={disabled ? 'Thinking…' : 'Ask your assistant anything'}
        disabled={disabled}
      />
      <button className="chat-composer__send" type="submit" disabled={disabled || !text.trim()}>
        Send
      </button>
    </form>
  )
}
