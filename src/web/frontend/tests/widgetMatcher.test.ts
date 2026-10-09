// Citrine Web UI — widgetMatcher Service Unit Tests
// Tests code block language normalization, chart classification, interactive widget inspection,
// and <pre> widget detection.

import { describe, expect, it } from 'vitest'
import {
  parseCodeLanguage,
  isChartLanguage,
  isInteractiveWidget,
  classifyWidget,
  isWidgetPre,
  extractTextFromChildren,
  sanitizeMarkdownContent,
  resolveWidgetTitle,
} from '../src/utils/widgetMatcher'

describe('widgetMatcher service', () => {
  describe('parseCodeLanguage', () => {
    it('extracts language from markdown className', () => {
      expect(parseCodeLanguage('language-widget:html')).toBe('widget:html')
      expect(parseCodeLanguage('language-widget:chart')).toBe('widget:chart')
      expect(parseCodeLanguage('language-python')).toBe('python')
      expect(parseCodeLanguage('language-SVG')).toBe('svg')
    })

    it('returns empty string when className is missing or unmatched', () => {
      expect(parseCodeLanguage(undefined)).toBe('')
      expect(parseCodeLanguage('')).toBe('')
      expect(parseCodeLanguage('hljs-code')).toBe('')
    })
  })

  describe('isChartLanguage', () => {
    it('recognizes declarative chart languages', () => {
      expect(isChartLanguage('widget:chart')).toBe(true)
      expect(isChartLanguage('chart:widget')).toBe(true)
      expect(isChartLanguage('chart')).toBe(true)
      expect(isChartLanguage('json:chart')).toBe(true)
    })

    it('rejects non-chart languages', () => {
      expect(isChartLanguage('json')).toBe(false)
      expect(isChartLanguage('html')).toBe(false)
      expect(isChartLanguage('widget:html')).toBe(false)
    })
  })

  describe('isInteractiveWidget', () => {
    it('recognizes explicit widget languages without inspecting code', () => {
      expect(isInteractiveWidget('widget:html', '<div>Hello</div>')).toBe(true)
      expect(isInteractiveWidget('widget', '<div>Hello</div>')).toBe(true)
      expect(isInteractiveWidget('widget:map', '<svg></svg>')).toBe(true)
      expect(isInteractiveWidget('widget:svg', '<svg></svg>')).toBe(true)
      expect(isInteractiveWidget('svg', '<svg></svg>')).toBe(true)
    })

    it('promotes HTML blocks to widgets when containing script or event handlers', () => {
      expect(isInteractiveWidget('html', '<button onclick="alert(1)">Click</button>')).toBe(true)
      expect(isInteractiveWidget('html', '<script>console.log(1)</script>')).toBe(true)
      expect(isInteractiveWidget('html', 'window.addEventListener("load", fn)')).toBe(true)
    })

    it('promotes HTML blocks to widgets when containing SVG or canvas elements', () => {
      expect(isInteractiveWidget('html', '<div class="c-map"><svg viewBox="0 0 100 100"></svg></div>')).toBe(true)
      expect(isInteractiveWidget('html', '<canvas id="myCanvas"></canvas>')).toBe(true)
    })

    it('does not classify static HTML without scripts or visual vector elements as a widget', () => {
      expect(isInteractiveWidget('html', '<p>Plain paragraph text</p>')).toBe(false)
      expect(isInteractiveWidget('html', '<h1>Heading</h1>')).toBe(false)
    })

    it('rejects general programming languages', () => {
      expect(isInteractiveWidget('python', 'print("hello")')).toBe(false)
      expect(isInteractiveWidget('typescript', 'const x = 1;')).toBe(false)
    })
  })

  describe('resolveWidgetTitle', () => {
    it('extracts title tag when present', () => {
      const html = '<html><head><title>System Metrics Monitor</title></head><body></body></html>'
      expect(resolveWidgetTitle(html)).toBe('System Metrics Monitor')
    })

    it('identifies SVG map markers', () => {
      expect(resolveWidgetTitle('<div class="c-map"><svg></svg></div>')).toBe('Interactive Map')
      expect(resolveWidgetTitle('<svg viewBox="0 0 500 300"></svg>')).toBe('Interactive Map')
    })

    it('falls back to default title', () => {
      expect(resolveWidgetTitle('<div>Counter: 0</div>')).toBe('Interactive Widget')
      expect(resolveWidgetTitle('<div>Timer</div>', 'Custom Title')).toBe('Custom Title')
    })
  })

  describe('classifyWidget', () => {
    it('classifies chart blocks accurately', () => {
      const res = classifyWidget('language-widget:chart', '{"type": "bar"}')
      expect(res.kind).toBe('chart')
      expect(res.language).toBe('widget:chart')
    })

    it('classifies interactive map widgets with proper title', () => {
      const mapRes = classifyWidget('language-html', '<div class="c-map"><svg viewBox="0 0 100 100"></svg></div>')
      expect(mapRes.kind).toBe('interactive')
      expect(mapRes.title).toBe('Interactive Map')

      const svgRes = classifyWidget('language-widget:map', '<svg></svg>')
      expect(svgRes.kind).toBe('interactive')
      expect(svgRes.title).toBe('Interactive Map')
    })

    it('extracts title tag when present in interactive widget code', () => {
      const res = classifyWidget('language-widget:html', '<html><head><title>Pomodoro Clock</title></head></html>')
      expect(res.kind).toBe('interactive')
      expect(res.title).toBe('Pomodoro Clock')
    })

    it('classifies general interactive apps with default title', () => {
      const appRes = classifyWidget('language-widget:html', '<div id="app"></div>')
      expect(appRes.kind).toBe('interactive')
      expect(appRes.title).toBe('Interactive Widget')
    })

    it('classifies normal code blocks as none', () => {
      const normalRes = classifyWidget('language-bash', 'echo "hello"')
      expect(normalRes.kind).toBe('none')
    })
  })

  describe('isWidgetPre', () => {
    it('identifies widget child in JSX structure', () => {
      const mockChild = {
        props: {
          className: 'language-widget:html',
          children: '<div>Interactive App</div>',
        },
      }
      expect(isWidgetPre([mockChild])).toBe(true)
    })

    it('returns false for standard code blocks', () => {
      const mockChild = {
        props: {
          className: 'language-python',
          children: 'def foo(): pass',
        },
      }
      expect(isWidgetPre([mockChild])).toBe(false)
    })
  })

  describe('extractTextFromChildren', () => {
    it('extracts nested strings, numbers, and arrays', () => {
      expect(extractTextFromChildren('hello')).toBe('hello')
      expect(extractTextFromChildren(42)).toBe('42')
      expect(extractTextFromChildren(['hello', ' ', 'world'])).toBe('hello world')
      expect(
        extractTextFromChildren({
          props: {
            children: ['nested', ' ', 123],
          },
        })
      ).toBe('nested 123')
    })
  })

  describe('sanitizeMarkdownContent', () => {
    it('strips outer markdown code block wrappers', () => {
      const wrapped = '```markdown\n# Real Content\nParagraph\n```'
      expect(sanitizeMarkdownContent(wrapped)).toBe('# Real Content\nParagraph')
    })

    it('strips outer md code block wrappers', () => {
      const wrapped = '```md\n# Real Content\n```'
      expect(sanitizeMarkdownContent(wrapped)).toBe('# Real Content')
    })

    it('leaves standard content intact', () => {
      const plain = '# Real Content\nSome text'
      expect(sanitizeMarkdownContent(plain)).toBe(plain)
      expect(sanitizeMarkdownContent('')).toBe('')
    })

    it('normalizes pseudo-XML <widget:html>...</widget> tags into fenced code blocks', () => {
      const xmlInput = [
        "Here's your map:",
        '',
        '<widget:html>',
        '<style>.road-map { background: #f4e8c1; }</style>',
        '<div class="road-map">',
        '  <h2>The Via Appia</h2>',
        '  <svg class="map-svg" viewBox="0 0 700 480"><rect fill="#f4e8c1"/></svg>',
        '</div>',
        '</widget>',
        '',
        '## Practical Tips for Your Roman Road Trip',
      ].join('\n')

      const sanitized = sanitizeMarkdownContent(xmlInput)
      expect(sanitized).toContain('```widget:html')
      expect(sanitized).toContain('```\n\n## Practical Tips')
      expect(sanitized).not.toContain('<widget:html>')
      expect(sanitized).not.toContain('</widget>')
      expect(sanitized).toContain('<svg class="map-svg"')
    })

    it('normalizes matched closing tags like </widget:chart>', () => {
      const xmlChart = '<widget:chart>\n{"type": "bar"}\n</widget:chart>'
      const sanitized = sanitizeMarkdownContent(xmlChart)
      expect(sanitized).toContain('```widget:chart')
      expect(sanitized).toContain('{"type": "bar"}')
    })

    it('normalizes plain <widget>...</widget> tags defaulting to widget:html', () => {
      const plainWidget = '<widget>\n<div>Widget content</div>\n</widget>'
      const sanitized = sanitizeMarkdownContent(plainWidget)
      expect(sanitized).toContain('```widget:html')
      expect(sanitized).toContain('<div>Widget content</div>')
    })

    it('normalizes unclosed <widget:html> at the end of streaming content', () => {
      const streamingInput = '<widget:html>\n<style>.map{}</style>\n<svg></svg>'
      const sanitized = sanitizeMarkdownContent(streamingInput)
      expect(sanitized).toContain('```widget:html')
      expect(sanitized).toContain('<svg></svg>\n```')
    })
  })
})
