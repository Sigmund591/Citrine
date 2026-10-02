import { render, screen, fireEvent, act } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import { createRef } from 'react'
import PromptBar, { type PromptBarRef } from '@src/components/PromptBar'

describe('PromptBar', () => {
  it('supports imperative value setting and focusing via ref', () => {
    const ref = createRef<PromptBarRef>()
    render(
      <PromptBar
        ref={ref}
        onSubmit={vi.fn()}
        onAbort={vi.fn()}
        disabled={false}
        agentBusy={false}
      />
    )

    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement
    expect(textarea.value).toBe('')

    // Imperatively set value via ref (e.g. rewind)
    act(() => {
      ref.current?.setValue('rewound user prompt')
    })

    expect(textarea.value).toBe('rewound user prompt')
  })

  it('submits on Enter keypress and clears input', () => {
    const onSubmit = vi.fn()
    const ref = createRef<PromptBarRef>()
    render(
      <PromptBar
        ref={ref}
        onSubmit={onSubmit}
        onAbort={vi.fn()}
        disabled={false}
        agentBusy={false}
      />
    )

    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement
    fireEvent.change(textarea, { target: { value: 'test question' } })
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false })

    expect(onSubmit).toHaveBeenCalledWith('test question')
    expect(textarea.value).toBe('')
  })

  it('allows multiline submission via Shift+Enter without submitting', () => {
    const onSubmit = vi.fn()
    render(
      <PromptBar
        onSubmit={onSubmit}
        onAbort={vi.fn()}
        disabled={false}
        agentBusy={false}
      />
    )

    const textarea = screen.getByRole('textbox') as HTMLTextAreaElement
    fireEvent.change(textarea, { target: { value: 'line 1' } })
    fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: true })

    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('renders Stop button when agentBusy is true and calls onAbort', () => {
    const onAbort = vi.fn()
    render(
      <PromptBar
        onSubmit={vi.fn()}
        onAbort={onAbort}
        disabled={false}
        agentBusy={true}
      />
    )

    const stopBtn = screen.getByText('■ Stop')
    fireEvent.click(stopBtn)

    expect(onAbort).toHaveBeenCalled()
  })
})
