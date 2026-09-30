// Citrine Web UI — Session Management Sidebar
// Mirrors src/tui/widgets/session_panel.py in the Textual TUI.

import { useState, useEffect, useCallback, useRef, type MouseEvent } from 'react'
import type { SessionItemInfo } from '../types'

interface SessionSidebarProps {
  isOpen: boolean
  onClose: () => void
  activeSessionId: string | null
  onSelectSession: (sessionId: string) => void
  onNewSession: () => void
  refreshTrigger?: number
}

export default function SessionSidebar({
  isOpen,
  onClose,
  activeSessionId,
  onSelectSession,
  onNewSession,
  refreshTrigger,
}: SessionSidebarProps) {
  const [sessions, setSessions] = useState<SessionItemInfo[]>([])
  const [searchQuery, setSearchQuery] = useState('')
  const [loading, setLoading] = useState(false)
  const [deletingId, setDeletingId] = useState<string | null>(null)

  const requestRef = useRef<AbortController | null>(null)
  const generationRef = useRef(0)
  const activeSessionRef = useRef(activeSessionId)
  activeSessionRef.current = activeSessionId

  const invalidate = useCallback(() => {
    generationRef.current += 1
    requestRef.current?.abort()
    requestRef.current = null
  }, [])

  const fetchSessions = useCallback(async (background = false) => {
    // Slow polls must finish rather than being repeatedly aborted by the timer.
    if (background && requestRef.current) return
    invalidate()
    const generation = generationRef.current
    const controller = new AbortController()
    requestRef.current = controller
    try {
      setLoading(true)
      const res = await fetch('/api/sessions', { signal: controller.signal })
      if (res.ok) {
        const data = await res.json()
        if (generation === generationRef.current) setSessions(data.sessions || [])
      }
    } catch (err) {
      if (!controller.signal.aborted) console.error('[Citrine] Failed to fetch sessions:', err)
    } finally {
      if (generation === generationRef.current) {
        requestRef.current = null
        setLoading(false)
      }
    }
  }, [invalidate])

  useEffect(() => {
    if (isOpen) void fetchSessions()
    return invalidate
  }, [isOpen, activeSessionId, fetchSessions, refreshTrigger, invalidate])

  // Bounded, consistent cadence also catches busy sessions in other tabs.
  useEffect(() => {
    if (!isOpen) return
    const interval = setInterval(() => { void fetchSessions(true) }, 3000)
    return () => clearInterval(interval)
  }, [isOpen, fetchSessions])

  const handleDelete = async (e: MouseEvent, id: string) => {
    e.stopPropagation()
    const generation = generationRef.current
    try {
      const res = await fetch(`/api/sessions/${encodeURIComponent(id)}`, { method: 'DELETE' })
      if (res.ok && generation === generationRef.current) {
        invalidate()
        setSessions((prev) => prev.filter((s) => s.id !== id))
        setDeletingId(null)
        if (activeSessionRef.current === id) {
          onNewSession()
        }
        if (isOpen) void fetchSessions()
      }
    } catch (err) {
      console.error('[Citrine] Failed to delete session:', err)
    }
  }

  const filteredSessions = sessions.filter((s) => {
    const q = searchQuery.toLowerCase().trim()
    if (!q) return true
    return s.title.toLowerCase().includes(q) || s.id.toLowerCase().includes(q)
  })

  return (
    <>
      {/* Mobile backdrop */}
      {isOpen && (
        <div
          className="fixed inset-0 bg-black/50 z-40 lg:hidden backdrop-blur-xs transition-opacity"
          onClick={onClose}
        />
      )}

      {/* Sidebar container */}
      <aside
        className={`fixed lg:static top-0 bottom-0 left-0 z-50 w-72 sm:w-80 bg-surface border-r border-rule flex flex-col transition-transform duration-300 ease-in-out ${
          isOpen ? 'translate-x-0' : '-translate-x-full lg:-ml-72 lg:sm:-ml-80'
        }`}
      >
        {/* Header */}
        <div className="p-3 border-b border-rule flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <span className="text-xs font-mono font-bold tracking-wider text-dim">
              SESSIONS ({sessions.length})
            </span>
          </div>

          <div className="flex items-center space-x-1">
            <button
              type="button"
              onClick={onNewSession}
              title="New Session"
              className="px-2 py-1 rounded bg-primary/20 text-primary text-xs font-medium hover:bg-primary/30 transition-colors flex items-center gap-1"
            >
              <span>+</span>
              <span>New</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              title="Close Sidebar (Ctrl+B)"
              className="p-1 text-dim hover:text-text rounded hover:bg-surface-hover transition-colors"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
              </svg>
            </button>
          </div>
        </div>

        {/* Search Bar */}
        <div className="p-2 border-b border-rule/50">
          <div className="relative">
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search sessions..."
              className="w-full bg-bg/60 text-text placeholder-dim text-xs rounded px-2.5 py-1.5 pl-7 border border-rule-subtle focus:border-accent outline-none"
            />
            <svg
              className="w-3.5 h-3.5 text-dim absolute left-2 top-2"
              fill="none"
              viewBox="0 0 24 24"
              stroke="currentColor"
            >
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M21 21l-6-6m2-5a7 7 0 11-14 0 7 7 0 0114 0z" />
            </svg>
            {searchQuery && (
              <button
                type="button"
                onClick={() => setSearchQuery('')}
                className="absolute right-2 top-1.5 text-dim hover:text-text text-xs"
              >
                ✕
              </button>
            )}
          </div>
        </div>

        {/* Session List */}
        <div className="flex-1 overflow-y-auto divide-y divide-rule-subtle/30 py-1">
          {loading && sessions.length === 0 ? (
            <div className="p-4 text-center text-xs text-dim animate-pulse">Loading sessions…</div>
          ) : filteredSessions.length === 0 ? (
            <div className="p-4 text-center text-xs text-dim">
              {searchQuery ? 'No matching sessions' : 'No past sessions yet'}
            </div>
          ) : (
            filteredSessions.map((session) => {
              const isActive = session.id === activeSessionId
              const isDeleting = deletingId === session.id

              return (
                <div
                  key={session.id}
                  onClick={() => onSelectSession(session.id)}
                  className={`group relative px-3 py-2.5 cursor-pointer transition-colors text-left flex items-start justify-between gap-2 ${
                    isActive
                      ? 'bg-surface-hover/80 border-l-2 border-primary pl-2.5'
                      : 'hover:bg-surface-hover/40'
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center space-x-1.5 mb-1">
                      {isActive && <span className="text-primary text-[11px] font-bold">▸</span>}
                      <p
                        className={`text-xs font-medium truncate ${
                          isActive ? 'text-text-bright font-semibold' : 'text-text'
                        }`}
                        title={session.title}
                      >
                        {session.title}
                      </p>
                    </div>

                    <div className="flex items-center space-x-2 text-[10px] text-dim font-mono">
                      {session.is_busy ? (
                        <span className="text-accent flex items-center gap-1 font-semibold animate-pulse">
                          <span>⧫</span> Working…
                        </span>
                      ) : (
                        <span>{session.relative_time}</span>
                      )}
                      <span>·</span>
                      <span>{session.turn_count} {session.turn_count === 1 ? 'turn' : 'turns'}</span>
                    </div>
                  </div>

                  {/* Actions / Delete confirmation */}
                  <div className="flex items-center pt-0.5" onClick={(e) => e.stopPropagation()}>
                    {isDeleting ? (
                      <div className="flex items-center space-x-1 bg-surface-bright rounded px-1.5 py-0.5 border border-rule">
                        <span className="text-[10px] text-danger font-mono">Del?</span>
                        <button
                          type="button"
                          onClick={(e) => handleDelete(e, session.id)}
                          className="text-[10px] text-danger hover:underline font-bold"
                        >
                          Yes
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeletingId(null)}
                          className="text-[10px] text-dim hover:text-text"
                        >
                          No
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setDeletingId(session.id)}
                        title="Delete Session"
                        className="opacity-0 group-hover:opacity-100 text-dim hover:text-danger p-1 rounded hover:bg-surface transition-opacity"
                      >
                        <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            strokeWidth={2}
                            d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"
                          />
                        </svg>
                      </button>
                    )}
                  </div>
                </div>
              )
            })
          )}
        </div>

        {/* Footer info */}
        <div className="p-2 border-t border-rule/50 text-[10px] font-mono text-dim/70 flex items-center justify-between px-3">
          <span>Toggle: Ctrl+B</span>
          <span>Citrine v0.5.0</span>
        </div>
      </aside>
    </>
  )
}
