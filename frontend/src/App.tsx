import { ChatPanel } from './components/ChatPanel'
import { ConnectionsPanel } from './components/ConnectionsPanel'
import { ProactivityPanel } from './components/ProactivityPanel'
import './App.css'

export default function App() {
  return (
    <div className="dashboard">
      <ProactivityPanel />
      <ChatPanel />
      <ConnectionsPanel />
    </div>
  )
}
