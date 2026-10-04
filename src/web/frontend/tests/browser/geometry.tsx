// Real production components and CSS, seeded locally: no App, socket, or backend.
import { useState } from 'react'
import { createRoot } from 'react-dom/client'
import { flushSync } from 'react-dom'
import ThinkingBlock from '@src/components/ThinkingBlock'
import ToolTerminal from '@src/components/ToolTerminal'
import ChatTimeline from '@src/components/ChatTimeline'
import type { Turn } from '@src/types'
import '@src/theme.generated.css'
import '@src/tokens.css'
import '@src/index.css'

const lines = (label: string, count = 100) => Array.from({ length: count }, (_, i) => `${label} ${i}: ${'wrapping content '.repeat(8)}`).join('\n')
const seed = (session = 'a'): Turn[] => [{ turnNumber: 1, userMessage: `Session ${session}`, workGroup: { blocks: [], finalized: false }, response: { title: 'Response', content: lines(session).replaceAll('\n', '\n\n'), nextSteps: [] } }]
function Fixture() {
  const [thought, setThought] = useState(lines('thought'))
  const [stdout, setStdout] = useState(lines('stdout'))
  const [turns, setTurns] = useState(seed)
  Object.assign(window, { geometry: {
    grow: (target: string, count = 5) => flushSync(() => {
      if (target === 'thought') setThought(s => s + '\n' + lines('partial thought', count))
      else if (target === 'tool') setStdout(s => s + '\n' + lines('partial stdout', count))
      else setTurns(s => s.map(t => ({ ...t, response: { ...t.response!, content: t.response!.content + '\n\n' + lines('last chunk', count).replaceAll('\n', '\n\n') } })))
    }),
    clear: () => flushSync(() => setTurns([])),
    navigate: () => flushSync(() => setTurns(seed('b'))),
  } })
  return <main style={{ height: '100vh', display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 12, padding: 12 }}>
    <section style={{ minWidth: 0, overflow: 'auto' }}>
      <div id="thought"><ThinkingBlock title="Partial thought" content={thought} finalized={false} identity="thought-a" /></div>
      <div id="tool"><ToolTerminal name="run_bash_command" target="seeded stdout" toolCallId="tool-a" status="running" stdout={stdout} approval={{ decision: 'approved', arguments: {}, diff: '--- a/example\n+++ b/example\n@@ -1 +1 @@\n-old\n+new' }} /></div>
    </section>
    <section id="timeline" style={{ display: 'flex', flexDirection: 'column', minHeight: 0, minWidth: 0 }}><ChatTimeline turns={turns} onNextStep={() => {}} /></section>
  </main>
}
createRoot(document.getElementById('root')!).render(<Fixture />)
