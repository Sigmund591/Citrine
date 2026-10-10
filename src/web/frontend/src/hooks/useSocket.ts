// Citrine Web UI — WebSocket Hook
// Purpose: Single source of truth for WebSocket connection lifecycle and event routing.
//          Owns flush-before-non-chunk ordering and chunk discard on abort or disconnect.

import { useEffect, useRef, useCallback } from 'react'
import type { ServerEvent, ClientMessage, SessionAction } from '../types'
import { ChunkBatcher } from './chunkBatcher'

interface UseSocketOptions {
  sessionId?: string
  dispatch: React.Dispatch<SessionAction>
  onSessionInit?: (sessionId: string) => void
}

export function useSocket({ sessionId, dispatch, onSessionInit }: UseSocketOptions) {
  const wsRef = useRef<WebSocket | null>(null)
  const connectedSessionIdRef = useRef<string | null>(null)
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const sessionIdRef = useRef<string | undefined>(sessionId)
  sessionIdRef.current = sessionId
  const batcherRef = useRef<ChunkBatcher | null>(null)

  const closeCurrentSocket = useCallback(() => {
    // Abort/disconnect path: pending buffered chunks belong to a dead stream.
    batcherRef.current?.discard()
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current)
      reconnectTimerRef.current = null
    }
    if (wsRef.current) {
      const ws = wsRef.current
      ws.onopen = null
      ws.onmessage = null
      ws.onerror = null
      ws.onclose = null
      if (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING) {
        ws.close()
      }
      wsRef.current = null
      connectedSessionIdRef.current = null
    }
  }, [])

  const connect = useCallback(() => {
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current)
      reconnectTimerRef.current = null
    }

    const targetSession = sessionIdRef.current

    // If socket is already open or connecting to this exact session, reuse it
    if (
      wsRef.current &&
      (wsRef.current.readyState === WebSocket.OPEN || wsRef.current.readyState === WebSocket.CONNECTING) &&
      connectedSessionIdRef.current === (targetSession || null)
    ) {
      return
    }

    // Cleanly close any old socket before establishing a new one
    closeCurrentSocket()

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const host = window.location.host
    const params = targetSession ? `?session_id=${encodeURIComponent(targetSession)}` : ''
    const url = `${protocol}//${host}/ws${params}`

    const ws = new WebSocket(url)
    wsRef.current = ws
    connectedSessionIdRef.current = targetSession || null

    const batcher = new ChunkBatcher((event) => {
      dispatch({ type: 'SERVER_EVENT', event })
    })
    batcherRef.current = batcher

    ws.onopen = () => {
      if (wsRef.current !== ws) return
      console.log('[Citrine] WebSocket connected (session: %s)', targetSession || '<new>')
    }

    let initialized = false
    let lastSeq = -1
    let closing = false
    const isCurrent = () => wsRef.current === ws && (
      sessionIdRef.current === targetSession ||
      (initialized && sessionIdRef.current === connectedSessionIdRef.current)
    )

    ws.onmessage = (evt) => {
      if (!isCurrent()) return
      try {
        const event: ServerEvent = JSON.parse(evt.data)

        if (event.type === 'session_init') {
          if (initialized || (targetSession && event.session_id !== targetSession)) return
          initialized = true
          lastSeq = event.seq ?? -1
          connectedSessionIdRef.current = event.session_id
          // Remember the assigned ID even before React commits the callback.
          sessionIdRef.current = event.session_id
          onSessionInit?.(event.session_id)
        } else {
          if (!initialized && event.type !== 'error' && event.type !== 'session_closing') return
          if (event.seq !== undefined) {
            if (event.seq <= lastSeq) return
            lastSeq = event.seq
          }
        }
        if (event.type === 'session_closing') closing = true
        if (event.type === 'chunk') {
          batcher.push(event)
        } else {
          // Preserve ordering: buffered chunks precede any non-chunk event.
          batcher.flush()
          dispatch({ type: 'SERVER_EVENT', event })
        }
      } catch (err) {
        console.error('[Citrine] Failed to parse event:', err)
      }
    }

    ws.onclose = (event) => {
      if (!isCurrent()) return
      console.log('[Citrine] WebSocket disconnected')
      dispatch({ type: 'DISCONNECTED' })
      wsRef.current = null
      connectedSessionIdRef.current = null

      // Closing/deleted sessions are fenced by the server; never recreate them.
      if (closing || event.code === 1008) return
      reconnectTimerRef.current = setTimeout(() => {
        connect()
      }, 3000)
    }

    ws.onerror = (err) => {
      if (wsRef.current !== ws) return
      console.error('[Citrine] WebSocket error:', err)
      ws.close()
    }
  }, [closeCurrentSocket, dispatch, onSessionInit])

  useEffect(() => {
    // Reconnect whenever sessionId changes
    if (connectedSessionIdRef.current !== (sessionId || null)) {
      connect()
    }
  }, [sessionId, connect])

  useEffect(() => {
    connect()
    return () => {
      closeCurrentSocket()
    }
  }, [connect, closeCurrentSocket])

  const send = useCallback((message: ClientMessage) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(message))
    } else {
      console.warn('[Citrine] Cannot send — WebSocket not connected')
    }
  }, [])

  return { send }
}
