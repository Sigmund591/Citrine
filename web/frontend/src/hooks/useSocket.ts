// Citrine Web UI — WebSocket Hook
// Manages the WebSocket lifecycle and dispatches server events to the reducer.

import { useEffect, useRef, useCallback } from 'react'
import type { ServerEvent, ClientMessage, SessionAction } from '../types'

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

  const closeCurrentSocket = useCallback(() => {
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

    ws.onopen = () => {
      if (wsRef.current !== ws) return
      console.log('[Citrine] WebSocket connected (session: %s)', targetSession || '<new>')
    }

    ws.onmessage = (evt) => {
      if (wsRef.current !== ws) return
      try {
        const event: ServerEvent = JSON.parse(evt.data)

        // session_init is special — we use it to confirm the connection
        if (event.type === 'session_init') {
          connectedSessionIdRef.current = event.session_id
          if (onSessionInit) {
            onSessionInit(event.session_id)
          }
          dispatch({
            type: 'CONNECTED',
            sessionId: event.session_id,
            model: event.model,
            commands: event.commands,
            memory: event.memory,
            tools: event.tools,
            skills: event.skills,
            disabledTools: event.disabled_tools,
            disabledSkills: event.disabled_skills,
          })
        }

        dispatch({ type: 'SERVER_EVENT', event })
      } catch (err) {
        console.error('[Citrine] Failed to parse event:', err)
      }
    }

    ws.onclose = () => {
      if (wsRef.current !== ws) return
      console.log('[Citrine] WebSocket disconnected')
      dispatch({ type: 'DISCONNECTED' })
      wsRef.current = null
      connectedSessionIdRef.current = null

      // Auto-reconnect after 3 seconds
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
