// Citrine Web UI — Declarative Audio Playback Context & Provider
// Coordinates text-to-speech streams across agent messages, dashboard murmurs,
// and other UI components. Enforces single-active-speaker concurrency, manages
// singleton AudioContext lifecycle, and ensures deterministic audio cleanup.

import React, { createContext, useContext, useState, useRef, useCallback, useEffect, useMemo } from 'react'

export type TTSStatus = 'idle' | 'loading' | 'playing'

export interface AudioPlaybackContextValue {
  activeId: string | null
  activeState: TTSStatus
  toggle: (id: string, text: string) => Promise<void>
  stop: () => void
  isPlaying: (id: string) => boolean
  isLoading: (id: string) => boolean
}

const defaultContextValue: AudioPlaybackContextValue = {
  activeId: null,
  activeState: 'idle',
  toggle: async () => {},
  stop: () => {},
  isPlaying: () => false,
  isLoading: () => false,
}

export const AudioPlaybackContext = createContext<AudioPlaybackContextValue>(defaultContextValue)

export function useAudioPlayback(): AudioPlaybackContextValue {
  return useContext(AudioPlaybackContext)
}

function getAudioContextClass(): typeof AudioContext | null {
  if (typeof window !== 'undefined') {
    const cls = window.AudioContext || (window as any).webkitAudioContext
    if (cls) return cls
  }
  if (typeof globalThis !== 'undefined' && (globalThis as any).AudioContext) {
    return (globalThis as any).AudioContext
  }
  return null
}

function getSpeechSynthesis(): SpeechSynthesis | null {
  if (typeof window !== 'undefined' && window.speechSynthesis) {
    return window.speechSynthesis
  }
  if (typeof globalThis !== 'undefined' && (globalThis as any).speechSynthesis) {
    return (globalThis as any).speechSynthesis
  }
  return null
}

function getSpeechSynthesisUtteranceClass(): typeof SpeechSynthesisUtterance | null {
  if (typeof window !== 'undefined' && window.SpeechSynthesisUtterance) {
    return window.SpeechSynthesisUtterance
  }
  if (typeof globalThis !== 'undefined' && (globalThis as any).SpeechSynthesisUtterance) {
    return (globalThis as any).SpeechSynthesisUtterance
  }
  return null
}

function base64ToArrayBuffer(base64: string): ArrayBuffer {
  const binaryString =
    typeof window !== 'undefined' && typeof window.atob === 'function'
      ? window.atob(base64)
      : typeof globalThis.atob === 'function'
      ? globalThis.atob(base64)
      : Buffer.from(base64, 'base64').toString('binary')
  const len = binaryString.length
  const bytes = new Uint8Array(len)
  for (let i = 0; i < len; i++) {
    bytes[i] = binaryString.charCodeAt(i)
  }
  return bytes.buffer
}

export interface AudioPlaybackProviderProps {
  children: React.ReactNode
  activeSessionId?: string
}

export function AudioPlaybackProvider({ children, activeSessionId }: AudioPlaybackProviderProps) {
  const [activeId, setActiveId] = useState<string | null>(null)
  const [activeState, setActiveState] = useState<TTSStatus>('idle')

  const currentSpeechIdRef = useRef<string | null>(null)
  const audioCtxRef = useRef<AudioContext | null>(null)
  const activeSourcesRef = useRef<AudioBufferSourceNode[]>([])
  const nextStartTimeRef = useRef<number>(0)
  const pendingCountRef = useRef<number>(0)
  const abortControllerRef = useRef<AbortController | null>(null)

  const getAudioContext = useCallback((): AudioContext | null => {
    const AudioContextClass = getAudioContextClass()
    if (!AudioContextClass) return null
    if (!audioCtxRef.current || audioCtxRef.current.state === 'closed') {
      audioCtxRef.current = new AudioContextClass()
    }
    return audioCtxRef.current
  }, [])

  const stop = useCallback(() => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort()
      abortControllerRef.current = null
    }
    if (activeSourcesRef.current.length > 0) {
      activeSourcesRef.current.forEach((source) => {
        try {
          source.stop()
        } catch {
          // Ignore if already stopped
        }
      })
      activeSourcesRef.current = []
    }
    nextStartTimeRef.current = 0
    pendingCountRef.current = 0

    const synth = getSpeechSynthesis()
    if (synth) {
      try {
        synth.cancel()
      } catch {
        // Ignore if error cancelling
      }
    }

    currentSpeechIdRef.current = null
    setActiveId(null)
    setActiveState('idle')
  }, [])

  // Automatically halt audio on session switch or provider unmount via effect cleanup
  useEffect(() => {
    return () => {
      stop()
    }
  }, [activeSessionId, stop])

  // Clean up AudioContext on unmount
  useEffect(() => {
    return () => {
      if (audioCtxRef.current && audioCtxRef.current.state !== 'closed') {
        try {
          audioCtxRef.current.close().catch(() => {})
        } catch {}
        audioCtxRef.current = null
      }
    }
  }, [])

  const playBrowserSpeechFallback = useCallback(
    (id: string, textToSpeak: string) => {
      if (activeSourcesRef.current.length > 0) {
        activeSourcesRef.current.forEach((s) => {
          try {
            s.stop()
          } catch {}
        })
        activeSourcesRef.current = []
      }
      nextStartTimeRef.current = 0
      pendingCountRef.current = 0

      const synth = getSpeechSynthesis()
      const UtteranceClass = getSpeechSynthesisUtteranceClass()
      if (!synth || !UtteranceClass) {
        if (currentSpeechIdRef.current === id) {
          currentSpeechIdRef.current = null
          setActiveId(null)
          setActiveState('idle')
        }
        return
      }

      try {
        synth.cancel()
        const cleaned = textToSpeak
          .replace(/```[\s\S]*?```/g, '')
          .replace(/`([^`]+)`/g, '$1')
          .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
          .replace(/[*_~#]/g, '')
          .trim()

        if (!cleaned) {
          if (currentSpeechIdRef.current === id) {
            currentSpeechIdRef.current = null
            setActiveId(null)
            setActiveState('idle')
          }
          return
        }

        const utterance = new UtteranceClass(cleaned)
        utterance.onend = () => {
          if (currentSpeechIdRef.current === id) {
            currentSpeechIdRef.current = null
            setActiveId(null)
            setActiveState('idle')
          }
        }
        utterance.onerror = () => {
          if (currentSpeechIdRef.current === id) {
            currentSpeechIdRef.current = null
            setActiveId(null)
            setActiveState('idle')
          }
        }
        currentSpeechIdRef.current = id
        setActiveId(id)
        setActiveState('playing')
        synth.speak(utterance)
      } catch {
        if (currentSpeechIdRef.current === id) {
          currentSpeechIdRef.current = null
          setActiveId(null)
          setActiveState('idle')
        }
      }
    },
    [],
  )

  const toggle = useCallback(
    async (id: string, text: string) => {
      // If this ID is already playing or loading, stop it
      if (currentSpeechIdRef.current === id && (activeState === 'playing' || activeState === 'loading')) {
        stop()
        return
      }

      // Stop any other active speaker across the app to prevent double-speak
      stop()

      currentSpeechIdRef.current = id
      setActiveId(id)

      // Synchronously unlock AudioContext during the user gesture
      const audioCtx = getAudioContext()
      if (audioCtx && audioCtx.state === 'suspended') {
        audioCtx.resume().catch((e) => console.warn('Could not resume AudioContext on gesture:', e))
      }

      if (!audioCtx) {
        playBrowserSpeechFallback(id, text)
        return
      }

      setActiveState('loading')

      const controller = new AbortController()
      abortControllerRef.current = controller

      let res: Response
      try {
        res = await fetch('/api/tts/stream', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text }),
          signal: controller.signal,
        })
      } catch (fetchErr: any) {
        if (controller.signal.aborted || currentSpeechIdRef.current !== id) {
          return
        }
        console.warn('Server TTS fetch failed, falling back to browser speech:', fetchErr)
        playBrowserSpeechFallback(id, text)
        return
      }

      if (controller.signal.aborted || currentSpeechIdRef.current !== id) {
        return
      }

      if (!res.ok || !res.body) {
        console.warn(`Server TTS returned HTTP ${res.status}, falling back to browser speech`)
        playBrowserSpeechFallback(id, text)
        return
      }

      try {
        if (audioCtx.state === 'suspended') {
          await audioCtx.resume()
        }

        if (controller.signal.aborted || currentSpeechIdRef.current !== id) {
          return
        }

        const reader = res.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        let chunkCount = 0
        let streamEnded = false

        const scheduleChunk = async (b64Audio: string) => {
          if (controller.signal.aborted || currentSpeechIdRef.current !== id || !audioCtx) return
          const arrayBuf = base64ToArrayBuffer(b64Audio)
          const audioBuffer = await audioCtx.decodeAudioData(arrayBuf)
          if (controller.signal.aborted || currentSpeechIdRef.current !== id) return

          const source = audioCtx.createBufferSource()
          source.buffer = audioBuffer
          source.connect(audioCtx.destination)

          const startTime = Math.max(audioCtx.currentTime, nextStartTimeRef.current)
          source.start(startTime)
          nextStartTimeRef.current = startTime + audioBuffer.duration

          pendingCountRef.current++
          activeSourcesRef.current.push(source)

          if (!controller.signal.aborted && currentSpeechIdRef.current === id) {
            setActiveState('playing')
          }

          source.onended = () => {
            activeSourcesRef.current = activeSourcesRef.current.filter((s) => s !== source)
            pendingCountRef.current = Math.max(0, pendingCountRef.current - 1)
            if (streamEnded && pendingCountRef.current === 0 && currentSpeechIdRef.current === id) {
              currentSpeechIdRef.current = null
              setActiveId(null)
              setActiveState('idle')
            }
          }
        }

        while (true) {
          if (controller.signal.aborted || currentSpeechIdRef.current !== id) break
          const { done, value } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          const lines = buffer.split('\n')
          buffer = lines.pop() || ''

          for (const line of lines) {
            if (controller.signal.aborted || currentSpeechIdRef.current !== id) break
            if (!line.trim()) continue
            try {
              const data = JSON.parse(line)
              if (data.audio) {
                chunkCount++
                await scheduleChunk(data.audio)
              }
            } catch (jsonErr) {
              console.warn('Error parsing TTS NDJSON line:', jsonErr)
            }
          }
        }

        if (controller.signal.aborted || currentSpeechIdRef.current !== id) {
          return
        }

        if (buffer.trim()) {
          try {
            const data = JSON.parse(buffer)
            if (data.audio) {
              chunkCount++
              await scheduleChunk(data.audio)
            }
          } catch (jsonErr) {
            console.warn('Error parsing trailing TTS NDJSON line:', jsonErr)
          }
        }

        if (controller.signal.aborted || currentSpeechIdRef.current !== id) {
          return
        }

        streamEnded = true
        if (chunkCount === 0) {
          if (!controller.signal.aborted && currentSpeechIdRef.current === id) {
            console.warn('TTS stream returned 0 chunks, falling back to browser speech')
            playBrowserSpeechFallback(id, text)
          }
        } else if (pendingCountRef.current === 0 && currentSpeechIdRef.current === id) {
          currentSpeechIdRef.current = null
          setActiveId(null)
          setActiveState('idle')
        }
      } catch (streamErr: any) {
        if (controller.signal.aborted || currentSpeechIdRef.current !== id) {
          return
        }
        console.error('Error during TTS streaming playback:', streamErr)
        stop()
      }
    },
    [activeState, stop, getAudioContext, playBrowserSpeechFallback],
  )

  const isPlaying = useCallback(
    (id: string) => activeId === id && activeState === 'playing',
    [activeId, activeState],
  )

  const isLoading = useCallback(
    (id: string) => activeId === id && activeState === 'loading',
    [activeId, activeState],
  )

  const value: AudioPlaybackContextValue = useMemo(
    () => ({
      activeId,
      activeState,
      toggle,
      stop,
      isPlaying,
      isLoading,
    }),
    [activeId, activeState, toggle, stop, isPlaying, isLoading],
  )

  return <AudioPlaybackContext.Provider value={value}>{children}</AudioPlaybackContext.Provider>
}
