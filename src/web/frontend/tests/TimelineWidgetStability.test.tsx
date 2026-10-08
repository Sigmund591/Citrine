// Citrine Web UI — Timeline & Widget Stability Tests
// Verifies that:
// 1. Interactive widgets inside AgentMessage do not unmount or recreate their iframe DOM node on re-render.
// 2. ChatTimeline memoization prevents prior turns (and their widgets) from re-rendering when subsequent turns stream.

import { render } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import AgentMessage from '../src/components/AgentMessage'
import ChatTimeline from '../src/components/ChatTimeline'
import type { Turn } from '../src/types'

describe('Timeline & Widget Stability', () => {
  const widgetResponseMarkdown = [
    'Here is an interactive app:',
    '',
    '```widget:html',
    '<div id="counter">App Content</div>',
    '```',
  ].join('\n')

  it('preserves the same iframe DOM instance across AgentMessage re-renders with same content', () => {
    const onNextStep = vi.fn()
    const { container, rerender } = render(
      <AgentMessage
        id="turn-1"
        content={widgetResponseMarkdown}
        title="Citrine"
        nextSteps={['Step 1']}
        onNextStep={onNextStep}
        tps={50}
      />
    )

    const initialIframe = container.querySelector('iframe')
    expect(initialIframe).not.toBeNull()

    // Re-render AgentMessage with new prop instance (e.g. telemetry update or parent re-render)
    rerender(
      <AgentMessage
        id="turn-1"
        content={widgetResponseMarkdown}
        title="Citrine"
        nextSteps={['Step 1']}
        onNextStep={onNextStep}
        tps={60}
      />
    )

    const nextIframe = container.querySelector('iframe')
    // The iframe DOM node must be identical (not unmounted and remounted!)
    expect(nextIframe).toBe(initialIframe)
  })

  it('preserves prior turn DOM and widget iframe when a new turn streams into ChatTimeline', () => {
    const onNextStep = vi.fn()

    const turn1: Turn = {
      turnNumber: 1,
      userMessage: 'Create an interactive widget',
      workGroup: { blocks: [], finalized: true },
      response: {
        content: widgetResponseMarkdown,
        title: 'Citrine',
        nextSteps: [],
      },
    }

    const { container, rerender } = render(
      <ChatTimeline
        turns={[turn1]}
        onNextStep={onNextStep}
      />
    )

    const turn1Iframe = container.querySelector('iframe')
    expect(turn1Iframe).not.toBeNull()

    // Now turn 2 starts and streams chunks
    const turn2Chunk1: Turn = {
      turnNumber: 2,
      userMessage: 'Now do something else',
      workGroup: {
        blocks: [
          {
            kind: 'agent',
            title: 'Thought',
            style: 'default',
            content: 'Streaming chunk 1...',
            finalized: false,
          },
        ],
        finalized: false,
      },
      response: null,
    }

    rerender(
      <ChatTimeline
        turns={[turn1, turn2Chunk1]}
        onNextStep={onNextStep}
      />
    )

    // The iframe in turn 1 must STILL be the exact same DOM node
    const turn1IframeAfterStream = container.querySelector('iframe')
    expect(turn1IframeAfterStream).toBe(turn1Iframe)

    // Stream chunk 2 into turn 2
    const turn2Chunk2: Turn = {
      ...turn2Chunk1,
      workGroup: {
        blocks: [
          {
            kind: 'agent',
            title: 'Thought',
            style: 'default',
            content: 'Streaming chunk 1... and chunk 2!',
            finalized: false,
          },
        ],
        finalized: false,
      },
    }

    rerender(
      <ChatTimeline
        turns={[turn1, turn2Chunk2]}
        onNextStep={onNextStep}
      />
    )

    // Still the exact same DOM element, zero unmounts/flickers
    expect(container.querySelector('iframe')).toBe(turn1Iframe)
  })

  it('renders SVG vector maps embedded in html blocks as interactive widgets', () => {
    const mapMarkdown = [
      'Here is the Roman road map:',
      '',
      '```html',
      '<div class="c-map"><svg viewBox="0 0 640 1000"><polygon points="205,45 168,175" fill="#efe3c6"/></svg></div>',
      '```',
    ].join('\n')

    const { container } = render(
      <AgentMessage
        id="turn-map"
        content={mapMarkdown}
        title="Citrine"
        nextSteps={[]}
        onNextStep={vi.fn()}
      />
    )

    const iframe = container.querySelector('iframe')
    expect(iframe).not.toBeNull()
    expect(iframe?.getAttribute('srcdoc')).toContain('c-map')
    expect(iframe?.getAttribute('srcdoc')).toContain('<svg')
  })
})
