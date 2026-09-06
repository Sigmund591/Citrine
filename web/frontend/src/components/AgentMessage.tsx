// Citrine Web UI — AgentMessage Component
// Renders the final response with markdown, mirroring src/ui/widgets/messages.py AgentMessage
// Includes an action toolbar with on-demand TTS synthesis and copy to clipboard.

import { useState, useRef, useEffect, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'

interface AgentMessageProps {
  content: string
  title: string
  nextSteps: string[]
  onNextStep?: (step: string) => void
}

type AudioStatus = 'idle' | 'loading' | 'playing'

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

export default function AgentMessage({ content, title, nextSteps, onNextStep }: AgentMessageProps) {
  const [ttsState, setTtsState] = useState<AudioStatus>('idle')
  const [copied, setCopied] = useState(false)

  const currentSourceRef = useRef<AudioBufferSourceNode | null>(null)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const abortControllerRef = useRef<AbortController | null>(null)
  const objectUrlRef = useRef<string | null>(null)

  const stopPlayback = useCallback(() => {
    if (abortControllerRef.current) {
      abortControllerRef.current.abort()
      abortControllerRef.current = null
    }
    if (currentSourceRef.current) {
      try {
        currentSourceRef.current.stop()
      } catch {
        // Ignore if already stopped
      }
      currentSourceRef.current = null
    }
    if (audioRef.current) {
      audioRef.current.pause()
      audioRef.current.currentTime = 0
      audioRef.current = null
    }
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current)
      objectUrlRef.current = null
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel()
    }
    setTtsState('idle')
  }, [])

  useEffect(() => {
    return () => {
      stopPlayback()
    }
  }, [stopPlayback])

  const playBrowserSpeechFallback = useCallback((textToSpeak: string) => {
    // Ensure any audio element is stopped before starting speech synthesis
    if (currentSourceRef.current) {
      try { currentSourceRef.current.stop() } catch {}
      currentSourceRef.current = null
    }
    if (audioRef.current) {
      audioRef.current.pause()
      audioRef.current = null
    }
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current)
      objectUrlRef.current = null
    }
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
      setTtsState('idle')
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
        setTtsState('idle')
        return
      }

      const utterance = new SpeechSynthesisUtterance(cleaned)
      utterance.onend = () => setTtsState('idle')
      utterance.onerror = () => setTtsState('idle')
      setTtsState('playing')
      window.speechSynthesis.speak(utterance)
    } catch {
      setTtsState('idle')
    }
  }, [])

  const handleToggleTTS = useCallback(async () => {
    if (ttsState === 'playing' || ttsState === 'loading') {
      stopPlayback()
      return
    }

    stopPlayback()

    // 1. Synchronously unlock AudioContext during the user's click gesture.
    // Because backend synthesis takes 5-15s, browser transient user activation will expire.
    // Unlocking AudioContext now guarantees playback will succeed after the fetch completes.
    const audioCtx = getAudioContext()
    if (audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume().catch((e) => console.warn('Could not resume AudioContext on gesture:', e))
    }

    setTtsState('loading')

    const controller = new AbortController()
    abortControllerRef.current = controller

    let res: Response
    try {
      res = await fetch('/api/tts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: content }),
        signal: controller.signal,
      })
    } catch (fetchErr: any) {
      if (controller.signal.aborted) {
        setTtsState('idle')
        return
      }
      console.warn('Server TTS fetch failed, falling back to browser speech:', fetchErr)
      playBrowserSpeechFallback(content)
      return
    }

    // If server TTS is disabled or unavailable, fallback to browser speech synthesis
    if (!res.ok) {
      console.warn(`Server TTS returned HTTP ${res.status}, falling back to browser speech`)
      playBrowserSpeechFallback(content)
      return
    }

    // Kokoro synthesized successfully — play Kokoro WAV exclusively via Web Audio API
    try {
      const arrayBuffer = await res.arrayBuffer()
      if (controller.signal.aborted) return

      if (audioCtx) {
        if (audioCtx.state === 'suspended') {
          await audioCtx.resume()
        }

        const audioBuffer = await audioCtx.decodeAudioData(arrayBuffer.slice(0))
        if (controller.signal.aborted) return

        if (currentSourceRef.current) {
          try { currentSourceRef.current.stop() } catch {}
          currentSourceRef.current = null
        }

        const source = audioCtx.createBufferSource()
        source.buffer = audioBuffer
        source.connect(audioCtx.destination)
        currentSourceRef.current = source

        source.onended = () => {
          if (currentSourceRef.current === source) {
            currentSourceRef.current = null
            setTtsState('idle')
          }
        }

        source.start(0)
        setTtsState('playing')
      } else {
        // Fallback for environments without Web Audio API
        const blob = new Blob([arrayBuffer], { type: 'audio/wav' })
        const audioUrl = URL.createObjectURL(blob)
        objectUrlRef.current = audioUrl

        const audio = new Audio(audioUrl)
        audioRef.current = audio

        audio.onended = () => {
          stopPlayback()
        }

        audio.onerror = (e) => {
          console.error('Kokoro audio playback error:', e, audio.error)
          stopPlayback()
        }

        await audio.play()
        setTtsState('playing')
      }
    } catch (playErr: any) {
      if (controller.signal.aborted) {
        setTtsState('idle')
        return
      }
      console.error('Failed to play Kokoro audio:', playErr)
      stopPlayback()
    }
  }, [content, ttsState, stopPlayback, playBrowserSpeechFallback])

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(content)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch (err) {
      console.error('Failed to copy text', err)
    }
  }, [content])

  if (!content.trim()) return null

  return (
    <div className="px-4 py-3 animate-slide-up">
      <div className="max-w-full">
        {/* Header */}
        <div className="flex items-center gap-2 mb-2">
          <div className="w-1.5 h-1.5 rounded-full bg-accent" />
          <span className="text-[10px] text-accent font-mono uppercase tracking-wider">{title}</span>
        </div>

        {/* Markdown content */}
        <div className="markdown-content text-sm leading-relaxed">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            rehypePlugins={[rehypeHighlight]}
          >
            {content}
          </ReactMarkdown>
        </div>

        {/* Action Toolbar */}
        <div className="flex items-center gap-2 mt-2.5 pt-2 border-t border-rule-subtle/50 text-dim">
          {/* TTS Speaker Button */}
          <button
            type="button"
            onClick={handleToggleTTS}
            title={
              ttsState === 'loading'
                ? 'Generating speech…'
                : ttsState === 'playing'
                ? 'Stop reading'
                : 'Read aloud'
            }
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-xs rounded transition-all duration-150 cursor-pointer select-none ${
              ttsState === 'playing'
                ? 'text-accent bg-accent/15 border border-accent/30 shadow-sm'
                : ttsState === 'loading'
                ? 'text-primary bg-primary/10 border border-primary/20'
                : 'text-dim hover:text-text-bright hover:bg-surface-hover border border-transparent'
            }`}
          >
            {ttsState === 'loading' ? (
              <>
                <svg className="w-3.5 h-3.5 animate-spin text-primary" viewBox="0 0 24 24" fill="none">
                  <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" fill="none" />
                  <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                </svg>
                <span className="text-[11px] font-medium">Generating…</span>
              </>
            ) : ttsState === 'playing' ? (
              <>
                <span className="relative flex h-2 w-2">
                  <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-accent opacity-75" />
                  <span className="relative inline-flex rounded-full h-2 w-2 bg-accent" />
                </span>
                <svg className="w-3.5 h-3.5 fill-current" viewBox="0 0 24 24">
                  <rect x="6" y="6" width="12" height="12" rx="2" />
                </svg>
                <span className="text-[11px] font-medium">Stop</span>
              </>
            ) : (
              <>
                <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
                  <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
                  <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
                </svg>
                <span className="text-[11px] font-medium">Read</span>
              </>
            )}
          </button>

          {/* Copy Button */}
          <button
            type="button"
            onClick={handleCopy}
            title={copied ? 'Copied to clipboard' : 'Copy response'}
            className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-xs rounded transition-all duration-150 cursor-pointer select-none ${
              copied
                ? 'text-success bg-success/15 border border-success/30'
                : 'text-dim hover:text-text-bright hover:bg-surface-hover border border-transparent'
            }`}
          >
            {copied ? (
              <>
                <svg className="w-3.5 h-3.5 text-success" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <polyline points="20 6 9 17 4 12" />
                </svg>
                <span className="text-[11px] font-medium">Copied!</span>
              </>
            ) : (
              <>
                <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                  <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                  <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
                </svg>
                <span className="text-[11px] font-medium">Copy</span>
              </>
            )}
          </button>
        </div>

        {/* Next steps */}
        {nextSteps.length > 0 && (
          <div className="flex flex-wrap gap-2 mt-3 pt-3 border-t border-rule-subtle/50">
            {nextSteps.map((step, i) => (
              <button
                key={i}
                onClick={() => onNextStep?.(step)}
                className="px-3 py-1.5 text-xs rounded-full border border-accent-dim text-accent
                         hover:bg-accent/10 hover:border-accent transition-all duration-200 cursor-pointer"
              >
                → {step}
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
