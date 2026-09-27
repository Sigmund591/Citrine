// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import type { ToolBlock, Turn, ServerEvent } from '../src/types'
import { initialState, sessionReducer } from '../src/reducer'
import ChatTimeline from '../src/components/ChatTimeline'
import WorkGroup from '../src/components/WorkGroup'

// Scrolling is owned/tested separately; these tests exercise the real badge components.
vi.mock('../src/hooks/useAutoScroll', () => ({
  useAutoScroll: () => ({ containerRef: null, sentinelRef: null, handleScroll: undefined }),
}))
vi.mock('../src/components/DashboardBanner', () => ({ default: () => null }))
vi.mock('../src/components/AgentMessage', () => ({ default: () => null }))

afterEach(cleanup)

function read(id: string, path = 'src/file.ts', start = 20, truncated = false): ToolBlock {
  return {
    kind: 'tool', toolCallId: id, name: 'read_file',
    target: `${path} (Lines ${start}→100)`,
    stdout: `--- ${path} (Lines ${start}-100) ---\n${start} | content\n` + (truncated
      ? `<system_notice>\n[... 60 LINES TRUNCATED: Lines 30 to 90 hidden to save context space. To read the middle, call read_file with path='${path}', start_line=30, end_line=90 ...]\n</system_notice>`
      : ''),
    status: 'success',
  }
}

function turn(blocks: ToolBlock[], turnNumber = 1, finalized = false): Turn {
  return { turnNumber, userMessage: 'Read files', workGroup: { blocks, finalized }, response: null }
}

function badges(): string[] {
  return screen.getAllByRole('button')
    .filter((button) => button.textContent?.includes('read_file'))
    .map((button) => button.textContent?.includes('Read Top and Bottom') ? 'top-bottom'
      : button.textContent?.includes('Read the Middle') ? 'middle'
      : button.textContent?.includes('Failed') ? 'failed' : 'none')
}

function timeline(turns: Turn[]) {
  return <ChatTimeline turns={turns} onNextStep={() => {}} />
}

describe('chronological truncation badges', () => {
  it('does not retroactively label an earlier-turn slice when a future truncation arrives', () => {
    const earlier = turn([read('earlier')])
    const view = render(timeline([earlier]))
    expect(badges()).toEqual(['none'])
    view.rerender(timeline([earlier, turn([read('later', 'src/file.ts', 1, true)], 2)]))
    expect(badges()).toEqual(['none', 'top-bottom'])
  })

  it('uses only preceding blocks inside a standalone WorkGroup', () => {
    render(<WorkGroup blocks={[read('early'), read('cut', 'src/file.ts', 1, true), read('late')]}
      finalized={false} />)
    expect(badges()).toEqual(['none', 'top-bottom', 'middle'])
  })

  it('uses same-turn order inside ChatTimeline and retains prior-turn truncations', () => {
    render(timeline([
      turn([read('early'), read('cut', 'src/file.ts', 1, true), read('late')]),
      turn([read('top', 'src/file.ts', 1), read('middle')], 2),
    ]))
    expect(badges()).toEqual(['none', 'top-bottom', 'middle', 'none', 'middle'])
  })

  it.each([
    ['src/file.ts', 'file.ts'],
    ['file.ts', 'src/file.ts'],
    ['/workspace/src/file.ts', 'src/file.ts'],
    ['src/file.ts', 'other/src/file.ts'],
    ['src/file.ts', 'src/other-file.ts'],
    ['src/file.ts', 'SRC/file.ts'],
  ])('keeps distinct file identities: %s versus %s', (first, second) => {
    render(timeline([turn([read('cut', first, 1, true), read('slice', second)])]))
    expect(badges()).toEqual(['top-bottom', 'none'])
  })

  it('normalizes dot segments and separators without including line ranges in identity', () => {
    render(timeline([turn([
      read('cut', './src//nested/../file.ts', 1, true),
      read('slice', 'src/file.ts', 40),
    ])]))
    expect(badges()).toEqual(['top-bottom', 'middle'])
  })

  it('uses the canonical output header across relative and absolute target labels', () => {
    const cut = read('cut', '/workspace/src/file.ts', 1, true)
    cut.target = './src/file.ts (Entire File)'
    const slice = read('slice', '/workspace/src/file.ts', 40)
    slice.target = 'src/file.ts (Lines 40→100)'
    render(timeline([turn([cut, slice])]))
    expect(badges()).toEqual(['top-bottom', 'middle'])
  })

  it('reads file identity from the backend header including the total line count', () => {
    const cut = read('cut', '/workspace/src/file.ts', 1, true)
    cut.target = './src/file.ts (Entire File)'
    cut.stdout = cut.stdout.replace('(Lines 1-100)', '(Lines 1-100 of 200)')
    const slice = read('slice', '/workspace/src/file.ts', 40)
    slice.stdout = slice.stdout.replace('(Lines 40-100)', '(Lines 40-100 of 200)')
    render(timeline([turn([cut, slice])]))
    expect(badges()).toEqual(['top-bottom', 'middle'])
  })

  it('does not take file identity from a path= string in literal file content', () => {
    const slice = read('slice', 'other.ts')
    slice.stdout = "20 | path='src/file.ts'\n"
    render(timeline([turn([read('cut', 'src/file.ts', 1, true), slice])]))
    expect(badges()).toEqual(['top-bottom', 'none'])
  })

  it('prefers actual output start line over a conflicting target range', () => {
    const top = read('top', 'src/file.ts', 1)
    top.target = 'src/file.ts (Lines 20→100)'
    render(timeline([turn([read('cut', 'src/file.ts', 1, true), top])]))
    expect(badges()).toEqual(['top-bottom', 'none'])
  })

  it('accepts a later slice from its target range when no output header exists', () => {
    const slice = read('slice')
    slice.stdout = '20 | <error> is literal source text, not an execution failure\n'
    render(timeline([turn([read('cut', 'src/file.ts', 1, true), slice])]))
    expect(badges()).toEqual(['top-bottom', 'middle'])
  })

  it('does not treat a successful file containing literal <error> as a failure', () => {
    const slice = read('slice')
    slice.stdout += '21 | <error>literal XML</error>\n'
    render(timeline([turn([read('cut', 'src/file.ts', 1, true), slice])]))
    expect(badges()).toEqual(['top-bottom', 'middle'])
  })

  it.each(['running', 'error'] as const)('does not promote a %s slice to a successful middle read', (status) => {
    const slice = { ...read('slice'), status }
    render(timeline([turn([read('cut', 'src/file.ts', 1, true), slice])]))
    expect(badges()).toEqual(['top-bottom', status === 'error' ? 'failed' : 'none'])
  })

  it('failed truncation output neither overrides failure nor seeds later badges', () => {
    const cut = { ...read('cut', 'src/file.ts', 1, true), status: 'error' as const }
    render(timeline([turn([cut, read('slice')])]))
    expect(badges()).toEqual(['failed', 'none'])
  })

  it('preserves badges after live events are reloaded as finalized turn data', () => {
    const blocks = [read('early'), read('cut', 'src/file.ts', 1, true), read('late')]
    let state = sessionReducer(initialState, { type: 'USER_MESSAGE', content: 'Read files' })
    const view = render(timeline(state.turns))
    for (const block of blocks) {
      const events: ServerEvent[] = [
        { type: 'tool_start', tool_call_id: block.toolCallId, name: block.name, target: block.target },
        { type: 'tool_stdout', tool_call_id: block.toolCallId, text: block.stdout },
        { type: 'tool_end', tool_call_id: block.toolCallId, name: block.name, target: block.target, status: block.status },
      ]
      for (const event of events) state = sessionReducer(state, { type: 'SERVER_EVENT', event })
      view.rerender(timeline(state.turns))
    }
    expect(badges()).toEqual(['none', 'top-bottom', 'middle'])
    view.unmount()
    const loaded = sessionReducer(initialState, {
      type: 'LOAD_SESSION', sessionId: 'reloaded',
      turns: JSON.parse(JSON.stringify([turn(blocks, 1, true)])),
    })
    render(timeline(loaded.turns))
    fireEvent.click(screen.getByRole('button', { name: /Completed/ }))
    expect(badges()).toEqual(['none', 'top-bottom', 'middle'])
  })

  it('drops truncation history when the timeline is replaced or rolled back', () => {
    const view = render(timeline([turn([read('cut', 'src/file.ts', 1, true), read('slice')])]))
    expect(badges()).toEqual(['top-bottom', 'middle'])
    view.rerender(timeline([turn([read('slice')])]))
    expect(badges()).toEqual(['none'])
  })
})
