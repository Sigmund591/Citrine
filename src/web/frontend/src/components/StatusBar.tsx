// Citrine Web UI — StatusBar Component
// Mirrors src/tui/widgets/status_bar.py

import type { StatusState, ToolBudgetState } from '../types'
import ModelSelector from './ModelSelector'

interface StatusBarProps {
  status: StatusState
  toolBudget: ToolBudgetState
  connected: boolean
  agentBusy: boolean
  model: string
  backend?: string
  onSelectModel?: (modelName: string, backend?: string) => void
}

function statusColor(state: string): string {
  const s = state.toLowerCase()
  if (s === 'idle') return 'text-success'
  if (s === 'disconnected') return 'text-danger'
  if (s.startsWith('thinking')) return 'text-warning'
  if (s.startsWith('executing') || s.startsWith('preparing')) return 'text-primary'
  if (s.startsWith('generating') || s.startsWith('streaming')) return 'text-accent'
  if (s.startsWith('finalizing')) return 'text-accent'
  return 'text-primary'
}

function statusIcon(state: string): string {
  const s = state.toLowerCase()
  if (s === 'idle') return '●'
  if (s === 'disconnected') return '○'
  if (s.startsWith('thinking')) return '◐'
  if (s.startsWith('executing')) return '⚙'
  if (s.startsWith('generating') || s.startsWith('streaming')) return '▸'
  return '◑'
}

export default function StatusBar({
  status,
  toolBudget,
  connected,
  agentBusy,
  model,
  backend,
  onSelectModel,
}: StatusBarProps) {
  const budgetRatio = toolBudget.total > 0 ? toolBudget.used / toolBudget.total : 0
  const budgetColor = budgetRatio < 0.6 ? 'text-success' : budgetRatio < 0.85 ? 'text-warning' : 'text-danger'

  return (
    <div className="flex items-center justify-between px-4 py-1.5 bg-surface border-t border-rule text-xs font-mono select-none">
      {/* Left: connection + status */}
      <div className="flex items-center gap-3">
        <span className={`flex items-center gap-1.5 ${statusColor(status.state)}`}>
          <span className={agentBusy ? 'animate-pulse-subtle' : ''}>{statusIcon(status.state)}</span>
          <span>{status.state}</span>
        </span>

        {!connected && (
          <span className="text-danger text-[10px] uppercase tracking-wider">reconnecting…</span>
        )}
      </div>

      {/* Center: provider & model selectors */}
      <div className="flex items-center justify-center">
        {onSelectModel ? (
          <ModelSelector
            currentModel={model}
            currentBackend={backend}
            onSelectModel={onSelectModel}
            disabled={agentBusy || !connected}
          />
        ) : (
          <div className="text-dim truncate max-w-[200px]">{model}</div>
        )}
      </div>

      {/* Right: telemetry */}
      <div className="flex items-center gap-4">
        {status.tps > 0 && (
          <span className="text-dim">
            {status.tps.toFixed(1)} <span className="text-rule">tok/s</span>
          </span>
        )}
        {status.ctxPct > 0 && (
          <span className={status.ctxPct > 85 ? 'text-danger' : status.ctxPct > 60 ? 'text-warning' : 'text-dim'}>
            ctx {status.ctxPct.toFixed(0)}%
          </span>
        )}
        {agentBusy && (
          <span className={`${budgetColor}`}>
            ⚙ {toolBudget.used}/{toolBudget.total}
          </span>
        )}
      </div>
    </div>
  )
}
