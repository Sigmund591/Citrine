// Citrine Web UI — Audio Playback & Declarative TTS Coordination Tests
// Tests AudioPlaybackContext, AudioPlaybackProvider, useTextToSpeech,
// single-speaker concurrency, session-switch auto-halt, and visual indicators.

import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { useState } from 'react'
import {
  AudioPlaybackProvider,
  useAudioPlayback,
} from '../src/context/AudioPlaybackContext'
import { useTextToSpeech } from '../src/hooks/useTextToSpeech'
import AgentMessage from '../src/components/AgentMessage'

const toB64 = (s: string) => Buffer.from(s).toString('base64')

// Web Audio API mock helper
class MockAudioBufferSourceNode {
  buffer: any = null
  onended: (() => void) | null = null
  connect = vi.fn()
  start = vi.fn()
  stop = vi.fn(() => {
    this.onended?.()
  })
}

class MockAudioContext {
  state: AudioContextState = 'running'
  currentTime = 0
  destination = {}

  resume = vi.fn(async () => {
    this.state = 'running'
  })

  close = vi.fn(async () => {
    this.state = 'closed'
  })

  decodeAudioData = vi.fn(async (_buffer: ArrayBuffer) => {
    return {
      duration: 1.5,
      numberOfChannels: 1,
      sampleRate: 24000,
    } as AudioBuffer
  })

  createBufferSource = vi.fn(() => {
    return new MockAudioBufferSourceNode() as unknown as AudioBufferSourceNode
  })
}

describe('AudioPlaybackContext & useAudioPlayback', () => {
  let mockSpeechSynthesis: any

  beforeEach(() => {
    Object.defineProperty(window, 'AudioContext', { value: MockAudioContext, writable: true, configurable: true })
    Object.defineProperty(globalThis, 'AudioContext', { value: MockAudioContext, writable: true, configurable: true })

    mockSpeechSynthesis = {
      speak: vi.fn((utterance: any) => {
        setTimeout(() => utterance.onend?.(), 10)
      }),
      cancel: vi.fn(),
    }
    Object.defineProperty(window, 'speechSynthesis', { value: mockSpeechSynthesis, writable: true, configurable: true })
    Object.defineProperty(globalThis, 'speechSynthesis', { value: mockSpeechSynthesis, writable: true, configurable: true })

    const MockUtterance = class {
      text: string
      onend: (() => void) | null = null
      onerror: (() => void) | null = null
      constructor(text: string) {
        this.text = text
      }
    }
    Object.defineProperty(window, 'SpeechSynthesisUtterance', { value: MockUtterance, writable: true, configurable: true })
    Object.defineProperty(globalThis, 'SpeechSynthesisUtterance', { value: MockUtterance, writable: true, configurable: true })
  })

  afterEach(() => {
    delete (window as any).AudioContext
    delete (globalThis as any).AudioContext
    delete (window as any).speechSynthesis
    delete (globalThis as any).speechSynthesis
    delete (window as any).SpeechSynthesisUtterance
    delete (globalThis as any).SpeechSynthesisUtterance
    vi.unstubAllGlobals()
  })

  it('provides safe fallback when used outside AudioPlaybackProvider', () => {
    function Consumer() {
      const playback = useAudioPlayback()
      return (
        <div>
          <span data-testid="active-id">{playback.activeId ?? 'none'}</span>
          <span data-testid="active-state">{playback.activeState}</span>
        </div>
      )
    }

    render(<Consumer />)
    expect(screen.getByTestId('active-id').textContent).toBe('none')
    expect(screen.getByTestId('active-state').textContent).toBe('idle')
  })

  it('manages single-speaker concurrency across distinct component IDs', async () => {
    function TwoSpeakers() {
      const speaker1 = useTextToSpeech('speaker-1')
      const speaker2 = useTextToSpeech('speaker-2')

      return (
        <div>
          <button data-testid="btn-1" onClick={() => void speaker1.toggle('Hello from speaker 1')}>
            Speaker 1: {speaker1.state}
          </button>
          <button data-testid="btn-2" onClick={() => void speaker2.toggle('Hello from speaker 2')}>
            Speaker 2: {speaker2.state}
          </button>
        </div>
      )
    }

    // Mock fetch with streaming NDJSON
    const stream = new ReadableStream({
      start(controller) {
        const encoder = new TextEncoder()
        controller.enqueue(encoder.encode(JSON.stringify({ audio: toB64('test audio') }) + '\n'))
        controller.close()
      },
    })

    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        body: stream,
      }),
    )

    render(
      <AudioPlaybackProvider>
        <TwoSpeakers />
      </AudioPlaybackProvider>,
    )

    // Initially both idle
    expect(screen.getByTestId('btn-1').textContent).toBe('Speaker 1: idle')
    expect(screen.getByTestId('btn-2').textContent).toBe('Speaker 2: idle')

    // Start speaker 1
    await act(async () => {
      fireEvent.click(screen.getByTestId('btn-1'))
    })

    expect(screen.getByTestId('btn-1').textContent).toContain('playing')
    expect(screen.getByTestId('btn-2').textContent).toBe('Speaker 2: idle')

    // Now start speaker 2; speaker 1 must halt immediately!
    const stream2 = new ReadableStream({
      start(controller) {
        const encoder = new TextEncoder()
        controller.enqueue(encoder.encode(JSON.stringify({ audio: toB64('audio 2') }) + '\n'))
        controller.close()
      },
    })
    vi.mocked(fetch).mockResolvedValueOnce({
      ok: true,
      body: stream2,
    } as any)

    await act(async () => {
      fireEvent.click(screen.getByTestId('btn-2'))
    })

    // Speaker 1 is now idle; speaker 2 is playing
    expect(screen.getByTestId('btn-1').textContent).toBe('Speaker 1: idle')
    expect(screen.getByTestId('btn-2').textContent).toContain('playing')

    // Re-toggling speaker 2 halts it
    await act(async () => {
      fireEvent.click(screen.getByTestId('btn-2'))
    })

    expect(screen.getByTestId('btn-1').textContent).toBe('Speaker 1: idle')
    expect(screen.getByTestId('btn-2').textContent).toBe('Speaker 2: idle')
  })

  it('automatically halts audio on session switch via effect cleanup', async () => {
    function Harness() {
      const [sessionId, setSessionId] = useState<string | undefined>('session-a')
      return (
        <div>
          <button data-testid="switch-session" onClick={() => setSessionId('session-b')}>
            Switch
          </button>
          <AudioPlaybackProvider activeSessionId={sessionId}>
            <Speaker />
          </AudioPlaybackProvider>
        </div>
      )
    }

    function Speaker() {
      const { state, toggle } = useTextToSpeech('turn-1')
      return (
        <button data-testid="speak" onClick={() => void toggle('Spoken response')}>
          Status: {state}
        </button>
      )
    }

    const stream = new ReadableStream({
      start(controller) {
        const encoder = new TextEncoder()
        controller.enqueue(encoder.encode(JSON.stringify({ audio: toB64('test') }) + '\n'))
        controller.close()
      },
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, body: stream }))

    render(<Harness />)

    // Start speaking in session A
    await act(async () => {
      fireEvent.click(screen.getByTestId('speak'))
    })
    expect(screen.getByTestId('speak').textContent).toBe('Status: playing')

    // Switch to session B
    await act(async () => {
      fireEvent.click(screen.getByTestId('switch-session'))
    })

    // Audio must be halted immediately
    expect(screen.getByTestId('speak').textContent).toBe('Status: idle')
  })

  it('automatically halts audio when active component unmounts', async () => {
    function Harness() {
      const [showSpeaker, setShowSpeaker] = useState(true)
      return (
        <AudioPlaybackProvider>
          <button data-testid="unmount-speaker" onClick={() => setShowSpeaker(false)}>
            Unmount
          </button>
          {showSpeaker && <ActiveSpeaker />}
          <StatusWatcher />
        </AudioPlaybackProvider>
      )
    }

    function ActiveSpeaker() {
      const { state, toggle } = useTextToSpeech('removable-speaker')
      return (
        <button data-testid="toggle-speaker" onClick={() => void toggle('Text')}>
          Speaker: {state}
        </button>
      )
    }

    function StatusWatcher() {
      const { activeId, activeState } = useAudioPlayback()
      return (
        <div data-testid="watcher">
          {activeId ?? 'none'}:{activeState}
        </div>
      )
    }

    const stream = new ReadableStream({
      start(controller) {
        const encoder = new TextEncoder()
        controller.enqueue(encoder.encode(JSON.stringify({ audio: toB64('test') }) + '\n'))
        controller.close()
      },
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, body: stream }))

    render(<Harness />)

    await act(async () => {
      fireEvent.click(screen.getByTestId('toggle-speaker'))
    })
    expect(screen.getByTestId('watcher').textContent).toBe('removable-speaker:playing')

    // Unmount the speaking component
    await act(async () => {
      fireEvent.click(screen.getByTestId('unmount-speaker'))
    })

    // Active playback has halted
    expect(screen.getByTestId('watcher').textContent).toBe('none:idle')
  })

  it('falls back to browser speech synthesis when server TTS fails', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 500,
      }),
    )

    function TestFallback() {
      const { state, toggle } = useTextToSpeech('fallback-test')
      return (
        <button data-testid="fallback-btn" onClick={() => void toggle('Fallback speech text')}>
          State: {state}
        </button>
      )
    }

    render(
      <AudioPlaybackProvider>
        <TestFallback />
      </AudioPlaybackProvider>,
    )

    await act(async () => {
      fireEvent.click(screen.getByTestId('fallback-btn'))
    })

    expect(mockSpeechSynthesis.speak).toHaveBeenCalled()
    expect(screen.getByTestId('fallback-btn').textContent).toBe('State: playing')
  })
})

describe('AgentMessage Visual Playback Indicator', () => {
  beforeEach(() => {
    Object.defineProperty(window, 'AudioContext', { value: MockAudioContext, writable: true, configurable: true })
    Object.defineProperty(globalThis, 'AudioContext', { value: MockAudioContext, writable: true, configurable: true })
  })

  afterEach(() => {
    delete (window as any).AudioContext
    delete (globalThis as any).AudioContext
    vi.unstubAllGlobals()
  })

  it('renders visual playback indicator when reading aloud', async () => {
    const stream = new ReadableStream({
      start(controller) {
        const encoder = new TextEncoder()
        controller.enqueue(encoder.encode(JSON.stringify({ audio: toB64('chunk') }) + '\n'))
        controller.close()
      },
    })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, body: stream }))

    render(
      <AudioPlaybackProvider>
        <AgentMessage
          id="turn-1"
          content="This is the agent response."
          title="Citrine"
          nextSteps={[]}
        />
      </AudioPlaybackProvider>,
    )

    // Initially, no indicator and Read button is displayed
    expect(screen.queryByTestId('audio-playback-indicator')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /read/i })).toBeInTheDocument()

    // Click Read to start audio
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /read/i }))
    })

    // Indicator must appear with "Speaking" badge and equalizer
    const indicator = screen.getByTestId('audio-playback-indicator')
    expect(indicator).toBeInTheDocument()
    expect(indicator.textContent).toContain('Speaking')

    // Stop button is now visible
    const stopButton = screen.getByRole('button', { name: /stop/i })
    expect(stopButton).toBeInTheDocument()

    // Stop playback
    await act(async () => {
      fireEvent.click(stopButton)
    })

    // Indicator is gone and Read button returns
    expect(screen.queryByTestId('audio-playback-indicator')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /read/i })).toBeInTheDocument()
  })
})
