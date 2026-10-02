// Citrine Web UI — Text-to-Speech Hook
// Streams arbitrary text to the server TTS endpoint (POST /api/tts/stream) and
// plays the resulting audio via the Web Audio API, falling back to the
// browser's built-in speechSynthesis when the server is unavailable.
// Extracted from AgentMessage.tsx so any component (agent replies, ambient
// murmurs, etc.) can read text aloud with identical playback behavior.

import { useState, useRef, useCallback, useEffect } from 'react'

export type TTSStatus = 'idle' | 'loading' | 'playing'

// Module-level reference to the stop function of whichever speaker is
// currently reading aloud. Ensures only ONE voice plays at any time across
// the app, preventing double-speak between e.g. a murmur and an agent reply.
let activePlaybackStopFn: (() => void) | null = null

export function stopAllTTS(): void {
  if (activePlaybackStopFn) {
    const prevStop = activePlaybackStopFn
    activePlaybackStopFn = null
    prevStop()
  }
}

// Shared singleton AudioContext to unlock audio output during user click gestures
let sharedAudioCtx: AudioContext | null = null

function getAudioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null
  const AudioContextClass = window.AudioContext || (window as any).webkitAudioContext
  if (!AudioContextClass) return null
  if (!sharedAudioCtx || sharedAudioCtx.state === 'closed') {
    sharedAudioCtx = new AudioContextClass()
  }
  return sharedAudioCtx
}

function base64ToArrayBuffer(base64: string): ArrayBuffer {
  const binaryString = window.atob(base64)
  const len = binaryString.length
  const bytes = new Uint8Array(len)
  for (let i = 0; i < len; i++) {
    bytes[i] = binaryString.charCodeAt(i)
  }
  return bytes.buffer
}

/**
 * Returns `{ state, toggle, stop }` for reading arbitrary text aloud.
 * `toggle(text)` starts playback (or stops it if already playing/loading).
 */
export function useTextToSpeech() {
  const [state, setState] = useState<TTSStatus>('idle')

  const activeSourcesRef = useRef<AudioBufferSourceNode[]>([])
  const nextStartTimeRef = useRef<number>(0)
  const pendingCountRef = useRef<number>(0)
  const abortControllerRef = useRef<AbortController | null>(null)

  const stop = useCallback(() => {
    if (activePlaybackStopFn === stop) {
      activePlaybackStopFn = null
    }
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

    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel()
    }
    setState('idle')
  }, [])

  useEffect(() => {
    return () => {
      stop()
    }
  }, [stop])

  const playBrowserSpeechFallback = useCallback((textToSpeak: string) => {
    // Ensure any audio source is stopped before starting speech synthesis
    if (activeSourcesRef.current.length > 0) {
      activeSourcesRef.current.forEach((s) => {
        try { s.stop() } catch {}
      })
      activeSourcesRef.current = []
    }
    nextStartTimeRef.current = 0
    pendingCountRef.current = 0

    if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
      setState('idle')
      if (activePlaybackStopFn === stop) {
        activePlaybackStopFn = null
      }
      return
    }
    try {
      window.speechSynthesis.cancel()
      // Strip code blocks and markdown punctuation for clean speech
      const cleaned = textToSpeak
        .replace(/```[\s\S]*?```/g, '')
        .replace(/`([^`]+)`/g, '$1')
        .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
        .replace(/[*_~#]/g, '')
        .trim()

      if (!cleaned) {
        setState('idle')
        if (activePlaybackStopFn === stop) {
          activePlaybackStopFn = null
        }
        return
      }

      const utterance = new SpeechSynthesisUtterance(cleaned)
      utterance.onend = () => {
        setState('idle')
        if (activePlaybackStopFn === stop) {
          activePlaybackStopFn = null
        }
      }
      utterance.onerror = () => {
        setState('idle')
        if (activePlaybackStopFn === stop) {
          activePlaybackStopFn = null
        }
      }
      setState('playing')
      window.speechSynthesis.speak(utterance)
    } catch {
      setState('idle')
      if (activePlaybackStopFn === stop) {
        activePlaybackStopFn = null
      }
    }
  }, [stop])

  const toggle = useCallback(async (text: string) => {
    if (state === 'playing' || state === 'loading') {
      stop()
      return
    }

    // Stop any other speaker currently reading aloud to prevent double-speak
    stopAllTTS()

    // Register this instance's stop callback
    activePlaybackStopFn = stop

    // 1. Synchronously unlock AudioContext during the user's click gesture.
    const audioCtx = getAudioContext()
    if (audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume().catch((e) => console.warn('Could not resume AudioContext on gesture:', e))
    }

    if (!audioCtx) {
      playBrowserSpeechFallback(text)
      return
    }

    setState('loading')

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
      if (controller.signal.aborted) {
        setState('idle')
        if (activePlaybackStopFn === stop) {
          activePlaybackStopFn = null
        }
        return
      }
      console.warn('Server TTS fetch failed, falling back to browser speech:', fetchErr)
      playBrowserSpeechFallback(text)
      return
    }

    if (controller.signal.aborted) {
      setState('idle')
      if (activePlaybackStopFn === stop) {
        activePlaybackStopFn = null
      }
      return
    }

    // If server TTS is disabled or unavailable, fallback to browser speech synthesis
    if (!res.ok) {
      console.warn(`Server TTS returned HTTP ${res.status}, falling back to browser speech`)
      playBrowserSpeechFallback(text)
      return
    }

    if (!res.body) {
      console.warn('Response body is missing, falling back to browser speech')
      playBrowserSpeechFallback(text)
      return
    }

    try {
      if (audioCtx.state === 'suspended') {
        await audioCtx.resume()
      }

      if (controller.signal.aborted) {
        setState('idle')
        if (activePlaybackStopFn === stop) {
          activePlaybackStopFn = null
        }
        return
      }

      const reader = res.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      let chunkCount = 0
      let streamEnded = false

      const scheduleChunk = async (b64Audio: string) => {
        if (controller.signal.aborted || !audioCtx) return
        const arrayBuf = base64ToArrayBuffer(b64Audio)
        const audioBuffer = await audioCtx.decodeAudioData(arrayBuf)
        if (controller.signal.aborted) return

        const source = audioCtx.createBufferSource()
        source.buffer = audioBuffer
        source.connect(audioCtx.destination)

        const startTime = Math.max(audioCtx.currentTime, nextStartTimeRef.current)
        source.start(startTime)
        nextStartTimeRef.current = startTime + audioBuffer.duration

        pendingCountRef.current++
        activeSourcesRef.current.push(source)

        // As soon as chunk 0 begins playback, transition to 'playing' (if not aborted)
        if (!controller.signal.aborted) {
          setState('playing')
        }

        source.onended = () => {
          activeSourcesRef.current = activeSourcesRef.current.filter((s) => s !== source)
          pendingCountRef.current = Math.max(0, pendingCountRef.current - 1)
          if (streamEnded && pendingCountRef.current === 0) {
            setState('idle')
            if (activePlaybackStopFn === stop) {
              activePlaybackStopFn = null
            }
          }
        }
      }

      while (true) {
        if (controller.signal.aborted) break
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop() || ''

        for (const line of lines) {
          if (controller.signal.aborted) break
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

      if (controller.signal.aborted) {
        setState('idle')
        if (activePlaybackStopFn === stop) {
          activePlaybackStopFn = null
        }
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

      if (controller.signal.aborted) {
        setState('idle')
        if (activePlaybackStopFn === stop) {
          activePlaybackStopFn = null
        }
        return
      }

      streamEnded = true
      if (chunkCount === 0) {
        if (!controller.signal.aborted) {
          console.warn('TTS stream returned 0 chunks, falling back to browser speech')
          playBrowserSpeechFallback(text)
        }
      } else if (pendingCountRef.current === 0) {
        setState('idle')
        if (activePlaybackStopFn === stop) {
          activePlaybackStopFn = null
        }
      }
    } catch (streamErr: any) {
      if (controller.signal.aborted) {
        setState('idle')
        if (activePlaybackStopFn === stop) {
          activePlaybackStopFn = null
        }
        return
      }
      console.error('Error during TTS streaming playback:', streamErr)
      stop()
    }
  }, [state, stop, playBrowserSpeechFallback])

  return { state, toggle, stop }
}
