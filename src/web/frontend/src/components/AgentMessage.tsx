// Citrine Web UI — AgentMessage Component
// Renders the final response with markdown, mirroring src/tui/widgets/messages.py AgentMessage
// Includes an action toolbar with on-demand TTS synthesis and copy to clipboard.

import { useState, useRef, useEffect, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'
import InteractiveWidget from './InteractiveWidget'
import ChartWidget from './ChartWidget'
import WidgetErrorBoundary from './WidgetErrorBoundary'

function extractTextFromChildren(children: any): string {
  if (!children) return ''
  if (typeof children === 'string') return children
  if (typeof children === 'number') return String(children)
  if (Array.isArray(children)) {
    return children.map(extractTextFromChildren).join('')
  }
  if (children.props?.children) {
    return extractTextFromChildren(children.props.children)
  }
  return ''
}

interface AgentMessageProps {
  content: string
  title: string
  nextSteps: string[]
  onNextStep?: (step: string) => void
}

type AudioStatus = 'idle' | 'loading' | 'playing'

// Module-level reference to the stop function of whichever AgentMessage is currently speaking.
// Ensures only ONE message reads aloud at any time across the app, preventing double-speak.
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

export default function AgentMessage({ content, title, nextSteps, onNextStep }: AgentMessageProps) {
  const [ttsState, setTtsState] = useState<AudioStatus>('idle')
  const [copied, setCopied] = useState(false)

  const activeSourcesRef = useRef<AudioBufferSourceNode[]>([])
  const nextStartTimeRef = useRef<number>(0)
  const pendingCountRef = useRef<number>(0)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  const abortControllerRef = useRef<AbortController | null>(null)
  const objectUrlRef = useRef<string | null>(null)

  const stopPlayback = useCallback(() => {
    if (activePlaybackStopFn === stopPlayback) {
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
    // Ensure any audio source is stopped before starting speech synthesis
    if (activeSourcesRef.current.length > 0) {
      activeSourcesRef.current.forEach((s) => {
        try { s.stop() } catch {}
      })
      activeSourcesRef.current = []
    }
    nextStartTimeRef.current = 0
    pendingCountRef.current = 0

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
      if (activePlaybackStopFn === stopPlayback) {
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
        setTtsState('idle')
        if (activePlaybackStopFn === stopPlayback) {
          activePlaybackStopFn = null
        }
        return
      }

      const utterance = new SpeechSynthesisUtterance(cleaned)
      utterance.onend = () => {
        setTtsState('idle')
        if (activePlaybackStopFn === stopPlayback) {
          activePlaybackStopFn = null
        }
      }
      utterance.onerror = () => {
        setTtsState('idle')
        if (activePlaybackStopFn === stopPlayback) {
          activePlaybackStopFn = null
        }
      }
      setTtsState('playing')
      window.speechSynthesis.speak(utterance)
    } catch {
      setTtsState('idle')
      if (activePlaybackStopFn === stopPlayback) {
        activePlaybackStopFn = null
      }
    }
  }, [stopPlayback])

  const handleToggleTTS = useCallback(async () => {
    if (ttsState === 'playing' || ttsState === 'loading') {
      stopPlayback()
      return
    }

    // Stop any other message currently reading aloud to prevent double-speak
    stopAllTTS()

    // Register this instance's stop callback
    activePlaybackStopFn = stopPlayback

    // 1. Synchronously unlock AudioContext during the user's click gesture.
    const audioCtx = getAudioContext()
    if (audioCtx && audioCtx.state === 'suspended') {
      audioCtx.resume().catch((e) => console.warn('Could not resume AudioContext on gesture:', e))
    }

    if (!audioCtx) {
      playBrowserSpeechFallback(content)
      return
    }

    setTtsState('loading')

    const controller = new AbortController()
    abortControllerRef.current = controller

    let res: Response
    try {
      res = await fetch('/api/tts/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: content }),
        signal: controller.signal,
      })
    } catch (fetchErr: any) {
      if (controller.signal.aborted) {
        setTtsState('idle')
        if (activePlaybackStopFn === stopPlayback) {
          activePlaybackStopFn = null
        }
        return
      }
      console.warn('Server TTS fetch failed, falling back to browser speech:', fetchErr)
      playBrowserSpeechFallback(content)
      return
    }

    if (controller.signal.aborted) {
      setTtsState('idle')
      if (activePlaybackStopFn === stopPlayback) {
        activePlaybackStopFn = null
      }
      return
    }

    // If server TTS is disabled or unavailable, fallback to browser speech synthesis
    if (!res.ok) {
      console.warn(`Server TTS returned HTTP ${res.status}, falling back to browser speech`)
      playBrowserSpeechFallback(content)
      return
    }

    if (!res.body) {
      console.warn('Response body is missing, falling back to browser speech')
      playBrowserSpeechFallback(content)
      return
    }

    try {
      if (audioCtx.state === 'suspended') {
        await audioCtx.resume()
      }

      if (controller.signal.aborted) {
        setTtsState('idle')
        if (activePlaybackStopFn === stopPlayback) {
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
          setTtsState('playing')
        }

        source.onended = () => {
          activeSourcesRef.current = activeSourcesRef.current.filter((s) => s !== source)
          pendingCountRef.current = Math.max(0, pendingCountRef.current - 1)
          if (streamEnded && pendingCountRef.current === 0) {
            setTtsState('idle')
            if (activePlaybackStopFn === stopPlayback) {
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
        setTtsState('idle')
        if (activePlaybackStopFn === stopPlayback) {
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
        setTtsState('idle')
        if (activePlaybackStopFn === stopPlayback) {
          activePlaybackStopFn = null
        }
        return
      }

      streamEnded = true
      if (chunkCount === 0) {
        if (!controller.signal.aborted) {
          console.warn('TTS stream returned 0 chunks, falling back to browser speech')
          playBrowserSpeechFallback(content)
        }
      } else if (pendingCountRef.current === 0) {
        setTtsState('idle')
        if (activePlaybackStopFn === stopPlayback) {
          activePlaybackStopFn = null
        }
      }
    } catch (streamErr: any) {
      if (controller.signal.aborted) {
        setTtsState('idle')
        if (activePlaybackStopFn === stopPlayback) {
          activePlaybackStopFn = null
        }
        return
      }
      console.error('Error during TTS streaming playback:', streamErr)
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

  const hasTable = /\|.*\|/.test(content)

  return (
    <div className="flex flex-col items-start px-4 pb-3 animate-slide-up">
      <div
        className={`w-fit min-w-0 bg-surface rounded-2xl rounded-bl-md px-4 py-3 sm:px-5 sm:py-3.5 border border-rule-subtle shadow-sm ${
          hasTable ? 'max-w-[96%] sm:max-w-[92%]' : 'max-w-[85%] sm:max-w-[80%]'
        }`}
      >
        {/* Header */}
        <div className="flex items-center gap-2 mb-2">
          <div className="w-1.5 h-1.5 rounded-full bg-accent" />
          <span className="text-[10px] text-accent font-mono uppercase tracking-wider">
            {!title || title.toLowerCase() === 'agent' ? 'Citrine' : title}
          </span>
        </div>

        {/* Markdown content */}
        <div className="markdown-content text-sm leading-relaxed break-words">
          <ReactMarkdown
            remarkPlugins={[remarkGfm]}
            rehypePlugins={[rehypeHighlight]}
            components={{
              table: ({ node, ...props }) => (
                <div className="my-3 overflow-x-auto max-w-full rounded-lg border border-rule bg-bg/40 shadow-inner">
                  <table className="min-w-full border-collapse text-left" {...props} />
                </div>
              ),
              pre: ({ node, children, ...props }: any) => {
                const codeChild = Array.isArray(children) ? children[0] : children
                const className = codeChild?.props?.className || ''
                const codeText = String(codeChild?.props?.children || '')

                const isWidget =
                  className.includes('language-widget') ||
                  className.includes('language-chart') ||
                  className.includes('language-html:widget') ||
                  (className.includes('language-html') &&
                    (codeText.includes('<script') ||
                      codeText.includes('onclick=') ||
                      codeText.includes('onchange=')))

                if (isWidget) {
                  return <div className="not-prose my-1">{children}</div>
                }

                return <pre {...props}>{children}</pre>
              },
              code: ({ node, className, children, ...props }: any) => {
                const codeString = extractTextFromChildren(children).replace(/\n$/, '')
                const langMatch = /language-([\w:-]+)/.exec(className || '')
                const lang = langMatch ? langMatch[1].toLowerCase() : ''

                // 1. Declarative Chart (Line, Bar, Area)
                if (lang === 'widget:chart' || lang === 'chart' || lang === 'json:chart') {
                  return (
                    <WidgetErrorBoundary rawContent={codeString} fallbackTitle="Chart Rendering Error">
                      <ChartWidget specJson={codeString} />
                    </WidgetErrorBoundary>
                  )
                }

                // 2. Sandboxed Interactive HTML/SVG (Timeline sliders, maps, mini-apps)
                if (
                  lang === 'widget:html' ||
                  lang === 'html:widget' ||
                  lang === 'widget' ||
                  (lang === 'html' &&
                    (codeString.includes('<script') ||
                      codeString.includes('onclick=') ||
                      codeString.includes('onchange=')))
                ) {
                  return (
                    <WidgetErrorBoundary rawContent={codeString} fallbackTitle="Interactive Widget Error">
                      <InteractiveWidget htmlContent={codeString} />
                    </WidgetErrorBoundary>
                  )
                }

                return (
                  <code className={className} {...props}>
                    {children}
                  </code>
                )
              },
            }}
          >
            {content}
          </ReactMarkdown>
        </div>
      </div>

      {/* Action Toolbar (outside the bubble) */}
      <div className="flex items-center gap-2 mt-1.5 px-1 text-dim">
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
          className={`inline-flex items-center gap-1.5 px-2 py-0.5 text-xs rounded transition-all duration-150 cursor-pointer select-none ${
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
          className={`inline-flex items-center gap-1.5 px-2 py-0.5 text-xs rounded transition-all duration-150 cursor-pointer select-none ${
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

      {/* Next steps (outside the bubble) */}
      {nextSteps.length > 0 && (
        <div
          className={`flex flex-wrap gap-2 mt-2 px-1 ${
            hasTable ? 'max-w-[96%] sm:max-w-[92%]' : 'max-w-[85%] sm:max-w-[80%]'
          }`}
        >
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
  )
}
