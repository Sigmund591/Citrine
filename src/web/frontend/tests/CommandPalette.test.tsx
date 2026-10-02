import { render, screen, fireEvent, act } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import CommandPalette from '@src/components/CommandPalette'
import { _resetModelsCache } from '@src/hooks/useModelsCache'

const sampleModels = [
  { name: 'llama3:8b', backend: 'ollama', size: '4.7GB' },
  { name: 'google/gemini-2.5-flash', backend: 'openrouter' },
]

const mockResponse = () =>
  ({
    ok: true,
    json: async () => ({
      models: sampleModels,
      active_backend: 'ollama',
      current_model: 'llama3:8b',
    }),
  }) as Response

describe('CommandPalette', () => {
  beforeEach(() => {
    _resetModelsCache()
    vi.restoreAllMocks()
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(mockResponse()))
  })

  it('renders commands and cached models when open', async () => {
    render(
      <CommandPalette
        isOpen={true}
        onClose={vi.fn()}
        commands={[{ name: 'help', description: 'Show help', aliases: ['h'] }]}
        onRunCommand={vi.fn()}
        onNewSession={vi.fn()}
        onToggleSidebar={vi.fn()}
        onSelectModel={vi.fn()}
      />
    )

    await act(async () => {})

    expect(screen.getByText('New Session')).toBeDefined()
    expect(screen.getByText('/help')).toBeDefined()
    expect(screen.getByText('Switch Model: llama3:8b')).toBeDefined()
    expect(screen.getByText('Switch Model: google/gemini-2.5-flash')).toBeDefined()
  })

  it('filters items based on user search query', async () => {
    render(
      <CommandPalette
        isOpen={true}
        onClose={vi.fn()}
        commands={[{ name: 'help', description: 'Show help', aliases: ['h'] }]}
        onRunCommand={vi.fn()}
        onNewSession={vi.fn()}
        onToggleSidebar={vi.fn()}
        onSelectModel={vi.fn()}
      />
    )

    await act(async () => {})

    const input = screen.getByPlaceholderText(/Type a command/i)
    fireEvent.change(input, { target: { value: 'gemini' } })

    expect(screen.getByText('Switch Model: google/gemini-2.5-flash')).toBeDefined()
    expect(screen.queryByText('Switch Model: llama3:8b')).toBeNull()
    expect(screen.queryByText('New Session')).toBeNull()
  })

  it('executes model switch and closes palette when model item is clicked', async () => {
    const onSelectModel = vi.fn()
    const onClose = vi.fn()

    render(
      <CommandPalette
        isOpen={true}
        onClose={onClose}
        commands={[]}
        onRunCommand={vi.fn()}
        onNewSession={vi.fn()}
        onToggleSidebar={vi.fn()}
        onSelectModel={onSelectModel}
      />
    )

    await act(async () => {})

    const modelItem = screen.getByText('Switch Model: llama3:8b')
    fireEvent.click(modelItem)

    expect(onSelectModel).toHaveBeenCalledWith('llama3:8b', 'ollama')
    expect(onClose).toHaveBeenCalled()
  })

  it('closes on Escape key press', () => {
    const onClose = vi.fn()
    render(
      <CommandPalette
        isOpen={true}
        onClose={onClose}
        commands={[]}
        onRunCommand={vi.fn()}
        onNewSession={vi.fn()}
        onToggleSidebar={vi.fn()}
      />
    )

    const modal = screen.getByPlaceholderText(/Type a command/i)
    fireEvent.keyDown(modal, { key: 'Escape' })

    expect(onClose).toHaveBeenCalled()
  })
})
