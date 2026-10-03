// Citrine Web UI — StreamingAgentBlock Tests
// ─────────────────────────────────────────────────────────────────────────────
// Tests component-level incremental markdown rendering, table rendering,
// deferred highlighting, and widget states.
// ─────────────────────────────────────────────────────────────────────────────

import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import StreamingAgentBlock from '../src/components/StreamingAgentBlock'

describe('StreamingAgentBlock Component', () => {
  it('renders null if content is empty or only whitespace', () => {
    const { container } = render(
      <StreamingAgentBlock content="" title="Citrine" finalized={false} />
    )
    expect(container.firstChild).toBeNull()

    const { container: whitespaceContainer } = render(
      <StreamingAgentBlock content={'   \n\n  '} title="Citrine" finalized={false} />
    )
    expect(whitespaceContainer.firstChild).toBeNull()
  })

  it('renders streaming paragraphs incrementally with stable memoized DOM nodes', () => {
    const { rerender } = render(
      <StreamingAgentBlock
        content="Paragraph one."
        title="Citrine"
        finalized={false}
      />
    )

    expect(screen.getByText('Paragraph one.')).toBeInTheDocument()

    // Append second paragraph using JS string with newlines
    rerender(
      <StreamingAgentBlock
        content={'Paragraph one.\n\nParagraph two is streaming...'}
        title="Citrine"
        finalized={false}
      />
    )

    expect(screen.getByText('Paragraph one.')).toBeInTheDocument()
    expect(screen.getByText('Paragraph two is streaming...')).toBeInTheDocument()

    // Grab reference to first paragraph DOM node now that it is a stable segment
    const stableP = screen.getByText('Paragraph one.')

    // Append more text to the trailing segment
    rerender(
      <StreamingAgentBlock
        content={'Paragraph one.\n\nParagraph two is streaming... and growing!'}
        title="Citrine"
        finalized={false}
      />
    )

    // The stable paragraph was NOT re-rendered; DOM node is identical instance
    expect(screen.getByText('Paragraph one.')).toBe(stableP)
    expect(screen.getByText('Paragraph two is streaming... and growing!')).toBeInTheDocument()
  })

  it('renders GFM tables with table elements and intact structure', () => {
    const tableMarkdown = [
      '| Header A | Header B |',
      '|----------|----------|',
      '| Data 1   | Data 2   |',
      '| Data 3   | Data 4   |',
    ].join('\n')

    render(
      <StreamingAgentBlock
        content={tableMarkdown}
        title="Citrine"
        finalized={false}
      />
    )

    const table = screen.getByRole('table')
    expect(table).toBeInTheDocument()
    expect(screen.getByText('Header A')).toBeInTheDocument()
    expect(screen.getByText('Header B')).toBeInTheDocument()
    expect(screen.getByText('Data 1')).toBeInTheDocument()
    expect(screen.getByText('Data 4')).toBeInTheDocument()
  })

  it('renders closed code blocks with copy button and CodeBlock component', () => {
    const codeMarkdown = [
      '```python',
      'def greet():',
      '    print("hello")',
      '```',
    ].join('\n')

    const { container } = render(
      <StreamingAgentBlock
        content={codeMarkdown}
        title="Citrine"
        finalized={false}
      />
    )

    const codeEl = container.querySelector('code')
    expect(codeEl).toBeInTheDocument()
    expect(codeEl?.textContent).toContain('def greet():')
    expect(codeEl?.textContent).toContain('print("hello")')
    expect(screen.getByRole('button', { name: /copy code/i })).toBeInTheDocument()
  })

  it('defers interactive widgets while streaming and renders placeholder', () => {
    const widgetMarkdown = [
      '```chart',
      '{"type": "bar", "data": [1, 2, 3]}',
      '```',
    ].join('\n')

    const { rerender } = render(
      <StreamingAgentBlock
        content={widgetMarkdown}
        title="Citrine"
        finalized={false}
      />
    )

    expect(screen.getByText(/generating chart\.\.\./i)).toBeInTheDocument()

    // Once finalized, placeholder disappears and widget renders
    rerender(
      <StreamingAgentBlock
        content={widgetMarkdown}
        title="Citrine"
        finalized={true}
      />
    )

    expect(screen.queryByText(/generating chart\.\.\./i)).toBeNull()
  })

  it('strips top-level markdown fence wrapper from LLM output', () => {
    const wrappedContent = [
      '```markdown',
      '## Sanitized Heading',
      '',
      'This should render normally without outer code block.',
      '```',
    ].join('\n')

    render(
      <StreamingAgentBlock
        content={wrappedContent}
        title="Citrine"
        finalized={true}
      />
    )

    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent('Sanitized Heading')
    expect(screen.getByText('This should render normally without outer code block.')).toBeInTheDocument()
  })
})
