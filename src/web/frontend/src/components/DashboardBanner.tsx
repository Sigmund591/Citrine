// Citrine Web UI — DashboardBanner Component
// Authentic boot dashboard with ASCII art, system identity, ambient murmurs,
// capabilities summary, quick-action prompts, and keyboard shortcut reference.
// Mirrors src/tui/widgets/banner.py from the Textual TUI.

import { useState, useEffect } from 'react'
import type { SystemInfo } from '../types'



const SUGGESTIONS = [
  {
    title: 'Depth Psychology',
    prompt: 'Explore an archetypal motif through the analytical psychology of C.G. Jung and Marie-Louise von Franz.',
    icon: '🕯️',
  },
  {
    title: 'Existential Philosophy',
    prompt: "Discuss Friedrich Nietzsche's critique of traditional values and the path toward human potential.",
    icon: '📜',
  },
  {
    title: 'Classic Cinema & Epics',
    prompt: "Dive into the history of the great 1950s–1960s Hollywood epics — what they accomplished for cinema, the behind-the-scenes scandals, on-set turmoil, and the financial disasters that nearly destroyed studios (e.g. Cleopatra, Ben-Hur, Fall of the Roman Empire).",
    icon: '🎬',
  },
  {
    title: 'Gaming Rabbit Holes',
    prompt: "Pick a fascinating gaming rabbit hole to dive into — whether it's an infamous fall-and-redemption arc, a chaotic development saga, or an engrossing community mystery — and unpack the full story in depth.",
    icon: '🕹️',
  },
  {
    title: 'Agentic Architecture',
    prompt: "Explain Citrine's 3-level memory system, ReAct execution loop, and architectural design.",
    icon: '🧠',
  },
  {
    title: 'Explore Workspace',
    prompt: 'Explore the workspace file tree and summarize the project structure and capabilities.',
    icon: '📂',
  },
]

const SHORTCUTS = [
  { key: 'Ctrl+B', desc: 'Toggle sidebar' },
  { key: 'Ctrl+K', desc: 'Command palette' },
  { key: 'Ctrl+I', desc: 'Agent inspector' },
  { key: 'Shift+Enter', desc: 'New line' },
  { key: 'Esc', desc: 'Abort run' },
  { key: '/', desc: 'Slash commands' },
]

interface DashboardBannerProps {
  onSelectPrompt: (prompt: string) => void
}

export default function DashboardBanner({ onSelectPrompt }: DashboardBannerProps) {
  const [info, setInfo] = useState<SystemInfo | null>(null)
  const [murmurIndex, setMurmurIndex] = useState(0)

  useEffect(() => {
    let mounted = true
    fetch('/api/system/info')
      .then((res) => (res.ok ? res.json() : null))
      .then((data: SystemInfo | null) => {
        if (mounted && data) {
          setInfo(data)
          if (data.murmurs && data.murmurs.length > 0) {
            setMurmurIndex(Math.floor(Math.random() * data.murmurs.length))
          }
        }
      })
      .catch((err) => console.error('[Citrine] Failed to fetch system info:', err))
    return () => {
      mounted = false
    }
  }, [])

  const currentMurmur =
    info?.murmurs && info.murmurs.length > 0
      ? info.murmurs[murmurIndex % info.murmurs.length]
      : 'Citrine is ready. Standing by for instructions.'

  const handleNextMurmur = () => {
    if (info?.murmurs && info.murmurs.length > 1) {
      setMurmurIndex((prev) => (prev + 1) % info.murmurs.length)
    }
  }

  return (
    <div className="flex flex-col items-center justify-center min-h-full py-8 px-4 max-w-4xl mx-auto animate-fade-in text-text">
      {/* Modern Brand Logo & Hero Header */}
      <div className="text-center select-none mb-6 relative w-full max-w-lg">
        {/* Subtle ambient radial glow behind logo */}
        <div className="absolute inset-0 -top-3 bg-gradient-to-b from-primary/15 via-primary/5 to-transparent blur-2xl rounded-full pointer-events-none" />

        <div className="relative flex flex-col items-center justify-center">
          {/* Glowing Gem Icon + Wordmark */}
          <div className="flex items-center justify-center gap-3.5 mb-2">
            <div className="relative flex items-center justify-center w-11 h-11 sm:w-12 sm:h-12 rounded-xl bg-gradient-to-br from-primary/25 via-primary/10 to-surface border border-primary/30 shadow-md shadow-primary/10">
              <span className="text-primary text-2xl sm:text-3xl font-mono animate-pulse-subtle select-none leading-none">
                ◆
              </span>
            </div>
            <h1 className="text-3xl sm:text-4xl md:text-5xl font-black tracking-[0.22em] font-mono bg-gradient-to-r from-primary via-primary-bright to-text-bright bg-clip-text text-transparent drop-shadow-sm">
              CITRINE
            </h1>
          </div>

          {/* Subtitle / Tagline */}
          <div className="flex items-center gap-2 text-xs sm:text-sm font-mono tracking-widest text-dim uppercase">
            <span className="h-px w-6 bg-rule-subtle" />
            <span>Unified Agentic Framework</span>
            <span className="h-px w-6 bg-rule-subtle" />
          </div>
        </div>
      </div>

      {/* Model & Workspace badge */}
      <div className="flex flex-wrap items-center justify-center gap-2 text-xs font-mono mb-4 text-center">
        <span className="px-2.5 py-1 rounded bg-primary/10 text-primary border border-primary/20 font-medium">
          {info?.model || 'Loading model…'}
        </span>
        <span
          className="px-2.5 py-1 rounded bg-surface border border-rule text-dim hover:text-text transition-colors truncate max-w-xs sm:max-w-md"
          title={info?.workspace || ''}
        >
          workspace: {info?.workspace_name || 'Citrine'}
        </span>
      </div>

      {/* Ambient Murmur Quote Card */}
      <div
        role="button"
        tabIndex={0}
        onClick={handleNextMurmur}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') handleNextMurmur()
        }}
        title="Click to cycle ambient murmur"
        className="group cursor-pointer w-full max-w-xl px-4 py-2.5 rounded-lg bg-surface/70 hover:bg-surface border border-rule/80 hover:border-accent/40 transition-all flex items-center justify-between gap-3 text-xs shadow-xs mb-6"
      >
        <span className="text-accent/70 group-hover:text-accent transition-colors select-none text-sm">
          ✦
        </span>
        <span className="italic flex-1 text-center font-serif text-xs sm:text-sm text-text-bright/90">
          “{currentMurmur}”
        </span>
        <span className="text-dim/60 group-hover:text-dim text-[11px] font-mono select-none transition-transform group-hover:rotate-45">
          ↻
        </span>
      </div>

      {/* Capabilities Overview Strip */}
      <div className="grid grid-cols-3 gap-2.5 w-full max-w-xl mb-6 text-center">
        <div className="p-2.5 rounded-lg bg-surface/50 border border-rule/60">
          <div className="text-base sm:text-lg font-mono font-bold text-text-bright">
            {info?.tools.length ?? '—'}
          </div>
          <div className="text-[11px] text-dim uppercase tracking-wider font-mono">Tools Ready</div>
        </div>
        <div className="p-2.5 rounded-lg bg-surface/50 border border-rule/60">
          <div className="text-base sm:text-lg font-mono font-bold text-accent">
            {info?.skills.length ?? '—'}
          </div>
          <div className="text-[11px] text-dim uppercase tracking-wider font-mono">Skills Loaded</div>
        </div>
        <div className="p-2.5 rounded-lg bg-surface/50 border border-rule/60">
          <div className="text-base sm:text-lg font-mono font-bold text-thinking">
            {info?.memory.docs_count ?? '—'}
          </div>
          <div className="text-[11px] text-dim uppercase tracking-wider font-mono">Memory Docs</div>
        </div>
      </div>

      {/* Suggested Quick Actions */}
      <div className="w-full max-w-2xl mb-6">
        <div className="text-[11px] font-mono uppercase tracking-wider text-dim text-center mb-2.5">
          Suggested Starters
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {SUGGESTIONS.map((s) => (
            <button
              key={s.title}
              type="button"
              onClick={() => onSelectPrompt(s.prompt)}
              className="p-3 rounded-lg bg-surface/60 hover:bg-surface-hover border border-rule/80 hover:border-primary/40 text-left transition-all flex items-start space-x-3 group"
            >
              <span className="text-lg select-none group-hover:scale-110 transition-transform">
                {s.icon}
              </span>
              <div className="flex-1 min-w-0">
                <div className="text-xs font-medium text-text-bright group-hover:text-primary transition-colors">
                  {s.title}
                </div>
                <div className="text-[11px] text-dim line-clamp-1 mt-0.5">{s.prompt}</div>
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* Keyboard Shortcuts Reference */}
      <div className="w-full max-w-xl pt-4 border-t border-rule/40">
        <div className="text-[10px] font-mono uppercase tracking-wider text-dim/80 text-center mb-2">
          Shortcuts
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-x-4 gap-y-1.5 text-[11px] font-mono">
          {SHORTCUTS.map((sc) => (
            <div key={sc.key} className="flex items-center justify-between gap-1 text-dim">
              <span className="text-primary/90 font-semibold">{sc.key}</span>
              <span className="text-dim/80 text-[10px]">{sc.desc}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
