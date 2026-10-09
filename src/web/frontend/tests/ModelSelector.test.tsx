import { render, screen, fireEvent, act } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import ModelSelector from '@src/components/ModelSelector'
import { _resetModelsCache } from '@src/hooks/useModelsCache'

const sampleModels = [
  { name: 'llama3:8b', backend: 'ollama', size: '4.7GB', family: 'llama' },
  { name: 'qwen2.5:7b', backend: 'ollama', size: '4.4GB', family: 'qwen' },
  { name: 'google/gemini-2.5-flash', backend: 'openrouter', family: 'gemini' },
  { name: 'anthropic/claude-3.5-sonnet', backend: 'openrouter', family: 'claude' },
  { name: 'gemini-1.5-pro', backend: 'gemini', family: 'gemini' },
]

const mockResponse = (models = sampleModels) =>
  ({
    ok: true,
    json: async () => ({
      models,
      active_backend: 'ollama',
      current_model: 'llama3:8b',
    }),
  }) as Response

describe('ModelSelector', () => {
  beforeEach(() => {
    _resetModelsCache()
    vi.restoreAllMocks()
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(mockResponse()))
  })

  it('renders active provider and model derived from props', async () => {
    render(
      <ModelSelector
        currentModel="llama3:8b"
        currentBackend="ollama"
        onSelectModel={vi.fn()}
      />
    )

    await act(async () => {})

    expect(screen.getByText('Local (Ollama)')).toBeDefined()
    expect(screen.getByText('llama3:8b')).toBeDefined()
  })

  it('derives provider from currentBackend prop dynamically without useEffect sync lag', async () => {
    const { rerender } = render(
      <ModelSelector
        currentModel="llama3:8b"
        currentBackend="ollama"
        onSelectModel={vi.fn()}
      />
    )
    await act(async () => {})
    expect(screen.getByText('Local (Ollama)')).toBeDefined()

    // Dynamically change incoming backend prop
    rerender(
      <ModelSelector
        currentModel="google/gemini-2.5-flash"
        currentBackend="openrouter"
        onSelectModel={vi.fn()}
      />
    )

    expect(screen.getByText('OpenRouter')).toBeDefined()
    expect(screen.getByText('google/gemini-2.5-flash')).toBeDefined()
  })

  it('derives provider from currentModel when currentBackend is undefined', async () => {
    render(
      <ModelSelector
        currentModel="gemini-1.5-pro"
        onSelectModel={vi.fn()}
      />
    )
    await act(async () => {})

    expect(screen.getByText('Gemini')).toBeDefined()
    expect(screen.getByText('gemini-1.5-pro')).toBeDefined()
  })

  it('shows models strictly for active provider in popover', async () => {
    render(
      <ModelSelector
        currentModel="llama3:8b"
        currentBackend="ollama"
        onSelectModel={vi.fn()}
      />
    )
    await act(async () => {})

    // Open models popover
    const modelBtn = screen.getByText('llama3:8b')
    fireEvent.click(modelBtn)

    // Should show ollama models, not openrouter or gemini
    expect(screen.getByText('qwen2.5:7b')).toBeDefined()
    expect(screen.queryByText('anthropic/claude-3.5-sonnet')).toBeNull()
  })

  it('selecting a model calls onSelectModel with model name and backend', async () => {
    const onSelect = vi.fn()
    render(
      <ModelSelector
        currentModel="llama3:8b"
        currentBackend="ollama"
        onSelectModel={onSelect}
      />
    )
    await act(async () => {})

    fireEvent.click(screen.getByText('llama3:8b'))
    const qwenBtn = screen.getByText('qwen2.5:7b')
    fireEvent.click(qwenBtn)

    expect(onSelect).toHaveBeenCalledWith('qwen2.5:7b', 'ollama')
  })

  it('switching provider selects the first model of that provider if current is not in it', async () => {
    const onSelect = vi.fn()
    render(
      <ModelSelector
        currentModel="llama3:8b"
        currentBackend="ollama"
        onSelectModel={onSelect}
      />
    )
    await act(async () => {})

    // Open provider popover
    fireEvent.click(screen.getByText('Local (Ollama)'))

    // Click OpenRouter
    const openRouterBtn = screen.getByText('OpenRouter')
    fireEvent.click(openRouterBtn)

    expect(onSelect).toHaveBeenCalledWith('google/gemini-2.5-flash', 'openrouter')
  })

  it('renders OpenRouter models in alphabetical order', async () => {
    render(
      <ModelSelector
        currentModel="google/gemini-2.5-flash"
        currentBackend="openrouter"
        onSelectModel={vi.fn()}
      />
    )
    await act(async () => {})

    // Open models popover
    fireEvent.click(screen.getByText('google/gemini-2.5-flash'))

    // In sampleModels: 'google/gemini-2.5-flash' is listed before 'anthropic/claude-3.5-sonnet'.
    // In alphabetical order, 'anthropic/claude-3.5-sonnet' must be displayed before 'google/gemini-2.5-flash'.
    const claudeOption = screen.getByText('anthropic/claude-3.5-sonnet')
    const geminiOptions = screen.getAllByText('google/gemini-2.5-flash')
    const geminiOption = geminiOptions[geminiOptions.length - 1] // list option inside popover

    // claudeOption precedes geminiOption in DOM order
    expect(claudeOption.compareDocumentPosition(geminiOption) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})
