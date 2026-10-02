import { act, fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import CodeBlock from '@src/components/CodeBlock'
import AgentMessage from '@src/components/AgentMessage'

describe('CodeBlock Component', () => {
  it('renders code content and an anchored icon-only copy button', () => {
    render(
      <CodeBlock>
        <code className="language-bash">echo "Hello Citrine"</code>
      </CodeBlock>
    )

    expect(screen.getByText('echo "Hello Citrine"')).toBeInTheDocument()
    const copyBtn = screen.getByRole('button', { name: /copy code/i })
    expect(copyBtn).toBeInTheDocument()
    expect(copyBtn).toHaveAttribute('title', 'Copy code')
    // Icon-only: button contains SVG icon without text
    expect(copyBtn.querySelector('svg')).toBeInTheDocument()
    expect(copyBtn).toHaveTextContent('')
  })

  it('copies the clean code text to clipboard and toggles Copied! state', async () => {
    vi.useFakeTimers()
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', {
      ...navigator,
      clipboard: { writeText },
    })

    render(
      <CodeBlock>
        <code className="language-bash">{"mkdir -p /mnt/test\n"}</code>
      </CodeBlock>
    )

    const copyBtn = screen.getByRole('button', { name: /copy code/i })
    await act(async () => {
      fireEvent.click(copyBtn)
    })

    expect(writeText).toHaveBeenCalledWith('mkdir -p /mnt/test')
    const copiedBtn = screen.getByRole('button', { name: /copied code/i })
    expect(copiedBtn).toBeInTheDocument()
    expect(copiedBtn).toHaveAttribute('title', 'Copied to clipboard')
    expect(copiedBtn).toHaveTextContent('')

    // Fast-forward 2 seconds to verify revert
    act(() => {
      vi.advanceTimersByTime(2000)
    })

    const revertedBtn = screen.getByRole('button', { name: /copy code/i })
    expect(revertedBtn).toBeInTheDocument()
    expect(revertedBtn).toHaveAttribute('title', 'Copy code')
  })
})

describe('AgentMessage code block integration', () => {
  it('renders CodeBlock with copy buttons for markdown code blocks', () => {
    const markdown = [
      'Here are the commands:',
      '```bash',
      'mkdir -p /mnt/970_Evo/Projects/Citrine/test-app',
      '```',
      'And another command:',
      '```bash',
      'cat > /mnt/970_Evo/Projects/Citrine/test-app/index.html << \'HTMLEOF\'',
      '<!DOCTYPE html>',
      'HTMLEOF',
      '```',
    ].join('\n')

    render(
      <AgentMessage
        content={markdown}
        title="Citrine"
        nextSteps={[]}
      />
    )

    expect(
      screen.getByText((_, el) => el?.tagName?.toLowerCase() === 'code' && (el?.textContent?.includes('mkdir -p /mnt/970_Evo/Projects/Citrine/test-app') ?? false))
    ).toBeInTheDocument()
    expect(
      screen.getByText((_, el) => el?.tagName?.toLowerCase() === 'code' && (el?.textContent?.includes('cat > /mnt/970_Evo/Projects/Citrine/test-app/index.html') ?? false))
    ).toBeInTheDocument()

    // 2 code block copy buttons + 1 full response copy button = 3 copy buttons total
    const copyButtons = screen.getAllByRole('button', { name: /copy/i })
    expect(copyButtons.length).toBe(3)
  })
})
