// Citrine Web UI — WebSocket Hook
// Manages the WebSocket lifecycle and dispatches server events to the reducer.

import { useEffect, useRef, useCallback } from 'react'
import type { ServerEvent, ClientMessage, SessionAction } from '../types'

interface UseSocketOptions {
  sessionId?: string
  dispatch: React.Dispatch<SessionAction>
}

export function useSocket({ sessionId, dispatch }: UseSocketOptions) {
  const wsRef = useRef<WebSocket | null>(null)
  const connectedSessionIdRef = useRef<string | null>(null)
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return

    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const host = window.location.host
    const params = sessionId ? `?session_id=${encodeURIComponent(sessionId)}` : ''
    const url = `${protocol}//${host}/ws${params}`

    const ws = new WebSocket(url)
    wsRef.current = ws

    ws.onopen = () => {
      console.log('[Citrine] WebSocket connected')
    }

    ws.onmessage = (evt) => {
      try {
        const event: ServerEvent = JSON.parse(evt.data)

        // session_init is special — we use it to confirm the connection
        if (event.type === 'session_init') {
          connectedSessionIdRef.current = event.session_id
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
      console.error('[Citrine] WebSocket error:', err)
      ws.close()
    }
  }, [sessionId, dispatch])

  useEffect(() => {
    // If already connected to this session, don't drop the connection
    if (
      wsRef.current?.readyState === WebSocket.OPEN &&
      ((sessionId && connectedSessionIdRef.current === sessionId) ||
       (!sessionId && connectedSessionIdRef.current !== null))
    ) {
      return
    }

    // If socket is open to a different session, close it before connecting
    if (wsRef.current) {
      wsRef.current.close()
      wsRef.current = null
      connectedSessionIdRef.current = null
    }

    connect()
  }, [sessionId, connect])

  useEffect(() => {
    return () => {
      if (reconnectTimerRef.current) {
        clearTimeout(reconnectTimerRef.current)
      }
      if (wsRef.current) {
        wsRef.current.close()
        wsRef.current = null
        connectedSessionIdRef.current = null
      }
    }
  }, [])

  const send = useCallback((message: ClientMessage) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(message))
    } else {
      console.warn('[Citrine] Cannot send — WebSocket not connected')
    }
  }, [])

  return { send }
}
