// Citrine Web UI — AgentStatePanel Component
// Collapsible right drawer showing live agent state:
// Turn count, active mode & skill, context/memory lines, live tool budget,
// recent tool execution log, and unlocked capabilities.
// Mirrors src/tui/widgets/agent_panel.py from the Textual TUI.

import { useState, useEffect, useCallback } from 'react'
import type { SessionState, SessionAction, SystemInfo } from '../types'

interface AgentStatePanelProps {
  isOpen: boolean
  onClose: () => void
  state: SessionState
  dispatch: (action: SessionAction) => void
  onToggleTool?: (name: string, enabled: boolean) => void
  onToggleAllTools?: (enabled: boolean) => void
  onToggleSkill?: (name: string, enabled: boolean) => void
  onToggleAllSkills?: (enabled: boolean) => void
}

export default function AgentStatePanel({
  isOpen,
  onClose,
  state,
  dispatch,
  onToggleTool,
  onToggleAllTools,
  onToggleSkill,
  onToggleAllSkills,
}: AgentStatePanelProps) {
  const [systemInfo, setSystemInfo] = useState<SystemInfo | null>(null)
  const [activeTab, setActiveTab] = useState<'state' | 'capabilities'>('state')

  // Global info is static display metadata, never session capabilities.
  useEffect(() => {
    const controller = new AbortController()
    fetch('/api/system/info', { signal: controller.signal })
      .then((res) => (res.ok ? res.json() : null))
      .then((data: SystemInfo | null) => {
        if (!controller.signal.aborted && data) setSystemInfo(data)
      })
      .catch((err) => {
        if (!controller.signal.aborted) console.error('[Citrine] Failed to fetch system info in inspector:', err)
      })
    return () => controller.abort()
  }, [])

  // Session capabilities come exclusively from the handshake and WS acks.
  // Abort and fence Home requests when a session arrives or the panel closes.
  useEffect(() => {
    if (state.sessionId || !isOpen || activeTab !== 'capabilities') return
    const controller = new AbortController()
    fetch('/api/system/capabilities', { signal: controller.signal })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (!controller.signal.aborted && data) {
          dispatch({
            type: 'SET_CAPABILITIES',
            tools: data.tools || [],
            skills: data.skills || [],
            disabledTools: data.disabled_tools || [],
            disabledSkills: data.disabled_skills || [],
          })
        }
      })
      .catch((err) => {
        if (!controller.signal.aborted) console.error('[Citrine] Failed to fetch capabilities:', err)
      })
    return () => controller.abort()
  }, [state.sessionId, isOpen, activeTab, dispatch])

  // Poll memory metrics every 5 seconds when inspector is open
  const pollMemory = useCallback(async () => {
    try {
      const res = await fetch('/api/system/state')
      if (res.ok) {
        const data = await res.json()
        if (data && data.memory) {
          dispatch({ type: 'SET_MEMORY', memory: data.memory })
        }
      }
    } catch {
      // Background poll failure is non-fatal
    }
  }, [dispatch])

  useEffect(() => {
    if (!isOpen) return
    pollMemory()
    const timer = setInterval(pollMemory, 5000)
    return () => clearInterval(timer)
  }, [isOpen, pollMemory])

  // Compute Turn and Budget
  const turnDisplay = String(Math.max(state.turns.length, 1)).padStart(2, '0')
  const skillDisplay =
    state.skill && state.skill !== '—'
      ? state.skill.replace(/\.md$/, '').replace(/_/g, ' ')
      : '—'

  const budgetUsed = state.toolBudget.used
  const budgetTotal = Math.max(state.toolBudget.total, 1)
  const budgetRemaining = Math.max(0, budgetTotal - budgetUsed)
  const budgetRatio = Math.min(budgetUsed / budgetTotal, 1)

  let budgetBarColor = 'bg-success'
  let budgetTextColor = 'text-success'
  if (budgetRatio >= 0.85) {
    budgetBarColor = 'bg-danger'
    budgetTextColor = 'text-danger'
  } else if (budgetRatio >= 0.6) {
    budgetBarColor = 'bg-warning'
    budgetTextColor = 'text-warning'
  }

  // Count tool calls in current turn
  const currentTurn = state.turns.length > 0 ? state.turns[state.turns.length - 1] : null
  const currentTurnTools =
    currentTurn?.workGroup.blocks.filter((b) => b.kind === 'tool') || []
  const currentTurnToolErrors = currentTurnTools.filter((b) => b.status === 'error').length

  // Empty session lists are authoritative too; never fall back to global info.
  const toolsList = state.tools.filter((t) => t !== 'final_answer')
  const skillsList = state.skills

  const handleToggleTool = async (tool: string) => {
    const willEnable = state.disabledTools.includes(tool)
    if (onToggleTool) {
      onToggleTool(tool, willEnable)
    } else if (!state.sessionId) {
      dispatch({ type: 'TOGGLE_TOOL', name: tool, enabled: willEnable })
      try {
        await fetch('/api/system/capabilities/toggle', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ kind: 'tool', name: tool, enabled: willEnable }),
        })
      } catch (err) {
        console.error('Failed to toggle tool:', err)
      }
    }
  }

  const handleToggleAllTools = async (enabled: boolean) => {
    if (onToggleAllTools) {
      onToggleAllTools(enabled)
    } else if (!state.sessionId) {
      dispatch({ type: 'TOGGLE_ALL_TOOLS', enabled })
      try {
        await fetch('/api/system/capabilities/toggle-all', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ kind: 'tool', enabled }),
        })
      } catch (err) {
        console.error('Failed to toggle all tools:', err)
      }
    }
  }

  const handleToggleSkill = async (skill: string) => {
    const willEnable = state.disabledSkills.includes(skill)
    if (onToggleSkill) {
      onToggleSkill(skill, willEnable)
    } else if (!state.sessionId) {
      dispatch({ type: 'TOGGLE_SKILL', name: skill, enabled: willEnable })
      try {
        await fetch('/api/system/capabilities/toggle', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ kind: 'skill', name: skill, enabled: willEnable }),
        })
      } catch (err) {
        console.error('Failed to toggle skill:', err)
      }
    }
  }

  const handleToggleAllSkills = async (enabled: boolean) => {
    if (onToggleAllSkills) {
      onToggleAllSkills(enabled)
    } else if (!state.sessionId) {
      dispatch({ type: 'TOGGLE_ALL_SKILLS', enabled })
      try {
        await fetch('/api/system/capabilities/toggle-all', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ kind: 'skill', enabled }),
        })
      } catch (err) {
        console.error('Failed to toggle all skills:', err)
      }
    }
  }

  return (
    <>
      {/* Mobile backdrop */}
      {isOpen && (
        <div
          className="fixed inset-0 bg-black/50 z-40 xl:hidden backdrop-blur-xs transition-opacity"
          onClick={onClose}
        />
      )}

      {/* Drawer container */}
      <aside
        className={`fixed xl:static top-0 bottom-0 right-0 z-50 w-72 sm:w-80 bg-surface border-l border-rule flex flex-col transition-transform duration-300 ease-in-out ${
          isOpen ? 'translate-x-0' : 'translate-x-full xl:-mr-72 xl:sm:-mr-80'
        }`}
      >
        {/* Header */}
        <div className="p-3 border-b border-rule flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <span className="text-primary font-mono text-xs font-bold">◆</span>
            <span className="text-xs font-mono font-bold tracking-wider text-text-bright">
              AGENT INSPECTOR
            </span>
          </div>

          <div className="flex items-center space-x-1">
            <div className="flex p-0.5 rounded bg-bg/80 border border-rule-subtle text-[10px] font-mono mr-1">
              <button
                type="button"
                onClick={() => setActiveTab('state')}
                className={`px-1.5 py-0.5 rounded ${
                  activeTab === 'state'
                    ? 'bg-surface-hover text-text-bright'
                    : 'text-dim hover:text-text'
                }`}
              >
                State
              </button>
              <button
                type="button"
                onClick={() => setActiveTab('capabilities')}
                className={`px-1.5 py-0.5 rounded ${
                  activeTab === 'capabilities'
                    ? 'bg-surface-hover text-text-bright'
                    : 'text-dim hover:text-text'
                }`}
              >
                Caps
              </button>
            </div>

            <button
              type="button"
              onClick={onClose}
              title="Close Inspector (Ctrl+I)"
              className="p-1 rounded hover:bg-surface-hover text-dim hover:text-text-bright transition-colors"
            >
              <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>
        </div>

        {/* Scrollable Content */}
        <div className="flex-1 overflow-y-auto p-3 space-y-4 text-xs font-mono">
          {activeTab === 'state' ? (
            <>
              {/* ── AGENT SECTION ─────────────────────────────────── */}
              <section className="space-y-2">
                <div className="flex items-center space-x-1.5 text-[11px] font-bold text-dim uppercase tracking-wider">
                  <span className="text-primary">◆</span>
                  <span>Agent Status</span>
                </div>

                <div className="grid grid-cols-2 gap-2 bg-bg/50 p-2.5 rounded-lg border border-rule-subtle">
                  <div>
                    <div className="text-[10px] text-dim uppercase">Turn</div>
                    <div className="text-base font-bold text-text-bright mt-0.5">
                      {turnDisplay}
                    </div>
                  </div>
                  <div>
                    <div className="text-[10px] text-dim uppercase">Mode</div>
                    <div className="text-xs font-bold text-accent uppercase mt-1">
                      {state.activeMode}
                    </div>
                  </div>
                  <div className="col-span-2 pt-1 border-t border-rule-subtle/50">
                    <div className="text-[10px] text-dim uppercase">Active Skill</div>
                    <div className="text-xs text-accent-dim truncate mt-0.5 capitalize">
                      {skillDisplay}
                    </div>
                  </div>
                </div>
              </section>

              {/* ── CONTEXT & MEMORY SECTION ──────────────────────── */}
              <section className="space-y-2">
                <div className="flex items-center space-x-1.5 text-[11px] font-bold text-dim uppercase tracking-wider">
                  <span className="text-accent">◇</span>
                  <span>Context & Memory</span>
                </div>

                <div className="bg-bg/50 p-2.5 rounded-lg border border-rule-subtle space-y-2">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center space-x-2 text-dim">
                      <span className="text-accent">🗂</span>
                      <span>Index (MEMORY.md)</span>
                    </div>
                    <span
                      className={`font-semibold ${
                        state.memory.index_lines > 0 ? 'text-success' : 'text-dim'
                      }`}
                    >
                      {state.memory.index_lines > 0
                        ? `${state.memory.index_lines}L`
                        : 'empty'}
                    </span>
                  </div>

                  <div className="flex items-center justify-between">
                    <div className="flex items-center space-x-2 text-dim">
                      <span className="text-accent">👤</span>
                      <span>User (USER.md)</span>
                    </div>
                    <span
                      className={`font-semibold ${
                        state.memory.user_lines > 0 ? 'text-success' : 'text-dim'
                      }`}
                    >
                      {state.memory.user_lines > 0
                        ? `${state.memory.user_lines}L`
                        : 'empty'}
                    </span>
                  </div>

                  <div className="flex items-center justify-between">
                    <div className="flex items-center space-x-2 text-dim">
                      <span className="text-accent">📚</span>
                      <span>Domain / Tools Docs</span>
                    </div>
                    <span className="font-semibold text-text-bright">
                      {state.memory.docs_count} docs
                    </span>
                  </div>
                </div>
              </section>

              {/* ── TOOL BUDGET SECTION ───────────────────────────── */}
              <section className="space-y-2">
                <div className="flex items-center justify-between text-[11px] font-bold text-dim uppercase tracking-wider">
                  <div className="flex items-center space-x-1.5">
                    <span className="text-warning">⚙</span>
                    <span>Tool Budget</span>
                  </div>
                  <span className={budgetTextColor}>
                    {budgetUsed}/{budgetTotal}
                  </span>
                </div>

                <div className="bg-bg/50 p-2.5 rounded-lg border border-rule-subtle space-y-2">
                  {/* Progress bar */}
                  <div className="w-full bg-surface h-2 rounded-full overflow-hidden border border-rule-subtle">
                    <div
                      className={`h-full transition-all duration-300 ${budgetBarColor}`}
                      style={{ width: `${Math.round(budgetRatio * 100)}%` }}
                    />
                  </div>

                  <div className="flex items-center justify-between text-[11px] text-dim">
                    <span>{budgetRemaining} remaining</span>
                    <span>{Math.round(budgetRatio * 100)}% used</span>
                  </div>

                  {currentTurnTools.length > 0 && (
                    <div className="pt-1.5 border-t border-rule-subtle/50 text-[10px] text-dim flex items-center justify-between">
                      <span>Turn calls: {currentTurnTools.length}</span>
                      {currentTurnToolErrors > 0 && (
                        <span className="text-danger font-semibold">
                          {currentTurnToolErrors} errors
                        </span>
                      )}
                    </div>
                  )}
                </div>
              </section>

              {/* ── RECENT TOOLS SECTION ──────────────────────────── */}
              <section className="space-y-2">
                <div className="flex items-center justify-between text-[11px] font-bold text-dim uppercase tracking-wider">
                  <div className="flex items-center space-x-1.5">
                    <span className="text-text-bright">⚡</span>
                    <span>Recent Tool Calls</span>
                  </div>
                  <span className="text-[10px] text-dim">
                    {state.recentTools.length}
                  </span>
                </div>

                <div className="bg-bg/50 p-2 rounded-lg border border-rule-subtle max-h-56 overflow-y-auto space-y-1.5">
                  {state.recentTools.length === 0 ? (
                    <div className="text-dim text-[11px] italic py-2 text-center">
                      (none yet)
                    </div>
                  ) : (
                    state.recentTools.map((t, idx) => (
                      <div
                        key={`${t.name}-${idx}`}
                        className="flex items-start justify-between gap-1.5 p-1.5 rounded hover:bg-surface/60 transition-colors text-[11px]"
                      >
                        <div className="flex items-start space-x-1.5 min-w-0 flex-1">
                          <span
                            className={`mt-0.5 select-none ${
                              t.status === 'success'
                                ? 'text-success'
                                : t.status === 'error'
                                ? 'text-danger'
                                : 'text-warning animate-pulse'
                            }`}
                          >
                            {t.status === 'success'
                              ? '✓'
                              : t.status === 'error'
                              ? '✗'
                              : '●'}
                          </span>
                          <div className="min-w-0 flex-1">
                            <div className="text-accent font-semibold truncate">
                              {t.name}
                            </div>
                            {t.target && (
                              <div
                                className="text-[10px] text-dim truncate max-w-[170px]"
                                title={t.target}
                              >
                                {t.target}
                              </div>
                            )}
                          </div>
                        </div>
                        {t.timestamp && (
                          <span className="text-[9px] text-dim/70 shrink-0 mt-0.5">
                            {t.timestamp}
                          </span>
                        )}
                      </div>
                    ))
                  )}
                </div>
              </section>
            </>
          ) : (
            /* ── CAPABILITIES TAB ────────────────────────────────── */
            <div className="space-y-4">
              {/* Unlocked Tools */}
              <section className="space-y-2">
                <div className="text-[11px] font-bold text-dim uppercase tracking-wider flex items-center justify-between">
                  <div className="flex items-center space-x-1.5">
                    <span className="text-accent">⚙</span>
                    <span>Tools ({toolsList.filter((t) => !state.disabledTools.includes(t)).length}/{toolsList.length})</span>
                  </div>
                  <div className="flex items-center space-x-1">
                    <button
                      type="button"
                      onClick={() => handleToggleAllTools(true)}
                      title="Enable all tools"
                      className="text-[10px] px-1.5 py-0.5 rounded bg-bg/80 hover:bg-surface-hover text-dim hover:text-accent-bright border border-rule-subtle transition-colors cursor-pointer"
                    >
                      All
                    </button>
                    <button
                      type="button"
                      onClick={() => handleToggleAllTools(false)}
                      title="Disable all tools"
                      className="text-[10px] px-1.5 py-0.5 rounded bg-bg/80 hover:bg-surface-hover text-dim hover:text-danger border border-rule-subtle transition-colors cursor-pointer"
                    >
                      None
                    </button>
                  </div>
                </div>

                <div className="flex flex-wrap gap-1">
                  {toolsList.length > 0 ? (
                    toolsList.map((tool) => {
                      const isEnabled = !state.disabledTools.includes(tool)
                      return (
                        <button
                          key={tool}
                          type="button"
                          onClick={() => handleToggleTool(tool)}
                          title={isEnabled ? `Click to disable ${tool}` : `Click to enable ${tool}`}
                          className={`px-2 py-0.5 rounded text-[11px] font-mono flex items-center gap-1 transition-all duration-150 cursor-pointer border ${
                            isEnabled
                              ? 'bg-accent/15 border-accent/60 text-accent-bright hover:bg-accent/25'
                              : 'bg-bg/40 border-rule-subtle/50 text-dim/40 line-through hover:text-dim hover:border-rule'
                          }`}
                        >
                          <span className="text-[9px] select-none">{isEnabled ? '✓' : '○'}</span>
                          <span>{tool}</span>
                        </button>
                      )
                    })
                  ) : (
                    <span className="text-dim italic">Loading tools…</span>
                  )}
                </div>
              </section>

              {/* Skills */}
              <section className="space-y-2 pt-2 border-t border-rule-subtle">
                <div className="text-[11px] font-bold text-dim uppercase tracking-wider flex items-center justify-between">
                  <div className="flex items-center space-x-1.5">
                    <span className="text-primary">✦</span>
                    <span>Skills ({skillsList.filter((s) => !state.disabledSkills.includes(s)).length}/{skillsList.length})</span>
                  </div>
                  <div className="flex items-center space-x-1">
                    <button
                      type="button"
                      onClick={() => handleToggleAllSkills(true)}
                      title="Enable all skills"
                      className="text-[10px] px-1.5 py-0.5 rounded bg-bg/80 hover:bg-surface-hover text-dim hover:text-primary-bright border border-rule-subtle transition-colors cursor-pointer"
                    >
                      All
                    </button>
                    <button
                      type="button"
                      onClick={() => handleToggleAllSkills(false)}
                      title="Disable all skills"
                      className="text-[10px] px-1.5 py-0.5 rounded bg-bg/80 hover:bg-surface-hover text-dim hover:text-danger border border-rule-subtle transition-colors cursor-pointer"
                    >
                      None
                    </button>
                  </div>
                </div>

                <div className="flex flex-wrap gap-1">
                  {skillsList.length > 0 ? (
                    skillsList.map((skill) => {
                      const isEnabled = !state.disabledSkills.includes(skill)
                      return (
                        <button
                          key={skill}
                          type="button"
                          onClick={() => handleToggleSkill(skill)}
                          title={isEnabled ? `Click to disable ${skill}` : `Click to enable ${skill}`}
                          className={`px-2 py-0.5 rounded text-[11px] font-mono flex items-center gap-1 transition-all duration-150 cursor-pointer border ${
                            isEnabled
                              ? 'bg-primary/15 border-primary/50 text-primary-bright hover:bg-primary/25'
                              : 'bg-bg/40 border-rule-subtle/50 text-dim/40 line-through hover:text-dim hover:border-rule'
                          }`}
                        >
                          <span className="text-[9px] select-none">{isEnabled ? '✓' : '○'}</span>
                          <span>{skill}</span>
                        </button>
                      )
                    })
                  ) : (
                    <span className="text-dim italic">Loading skills…</span>
                  )}
                </div>
              </section>
            </div>
          )}
        </div>

        {/* Global workspace metadata is display-only; model stays session-owned. */}
        <div className="p-2.5 border-t border-rule bg-bg/40 text-[10px] text-dim flex items-center justify-between">
          <span className="truncate" title={systemInfo?.workspace}>{systemInfo?.workspace_name}</span>
          <span className="truncate">{state.model}</span>
          <kbd className="px-1 py-0.5 rounded bg-surface border border-rule font-mono">
            Ctrl+I
          </kbd>
        </div>
      </aside>
    </>
  )
}
