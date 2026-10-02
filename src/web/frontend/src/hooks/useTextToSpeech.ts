// Citrine Web UI — Text-to-Speech Hook
// Declarative hook that integrates with AudioPlaybackContext to coordinate
// on-demand speech synthesis with turn/block ID tracking and automatic cleanup.

import { useId, useRef, useCallback, useEffect } from 'react'
import { useAudioPlayback, type TTSStatus } from '../context/AudioPlaybackContext'

export type { TTSStatus }

export interface UseTextToSpeechOptions {
  id?: string
}

/**
 * Returns `{ state, toggle, stop, isPlaying, isLoading, activeId }` for reading text aloud.
 * Binds to an optional explicit ID (e.g. `turn-1` or `dashboard-murmur`) or an auto-generated ID.
 * Halts active speech automatically when the calling component unmounts.
 */
export function useTextToSpeech(optionsOrId?: string | UseTextToSpeechOptions) {
  const generatedId = useId()
  const id = typeof optionsOrId === 'string'
    ? optionsOrId
    : optionsOrId?.id || generatedId

  const playback = useAudioPlayback()
  const isCurrent = playback.activeId === id
  const state: TTSStatus = isCurrent ? playback.activeState : 'idle'

  const activeRef = useRef(false)
  activeRef.current = isCurrent

  const stopRef = useRef(playback.stop)
  stopRef.current = playback.stop

  const toggle = useCallback(
    (text: string) => {
      return playback.toggle(id, text)
    },
    [playback, id],
  )

  const stop = useCallback(() => {
    if (playback.activeId === id) {
      playback.stop()
    }
  }, [playback, id])

  useEffect(() => {
    return () => {
      // Only on unmount: if this instance was active when unmounting, halt playback
      if (activeRef.current) {
        stopRef.current()
      }
    }
  }, [])

  return {
    state,
    toggle,
    stop,
    isPlaying: state === 'playing',
    isLoading: state === 'loading',
    activeId: playback.activeId,
  }
}
