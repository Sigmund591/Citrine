// Citrine Web UI — Widget Detection & Classification Service
// Purpose: Single source of truth for code fence language parsing, AST child string extraction,
//          and visual widget classification (`WidgetClassification`: chart | interactive | none)
//          across AgentMessage and StreamingAgentBlock.

export type WidgetKind = 'chart' | 'interactive' | 'none'

export interface WidgetClassification {
  kind: WidgetKind
  language: string
  code: string
  title?: string
}

/**
 * Extracts raw textual content from React element children recursively.
 */
export function extractTextFromChildren(children: unknown): string {
  if (!children) return ''
  if (typeof children === 'string') return children
  if (typeof children === 'number') return String(children)
  if (Array.isArray(children)) {
    return children.map(extractTextFromChildren).join('')
  }
  if (typeof children === 'object' && children !== null && 'props' in children) {
    const props = (children as { props?: { children?: unknown } }).props
    if (props && 'children' in props) {
      return extractTextFromChildren(props.children)
    }
  }
  return ''
}

/**
 * Extracts normalized language token from a markdown code block className.
 * e.g. "language-widget:html" -> "widget:html"
 */
export function parseCodeLanguage(className?: string): string {
  if (!className) return ''
  const match = /language-([\w:-]+)/i.exec(className)
  return match ? match[1].toLowerCase() : ''
}

/**
 * Determines whether a code fence language represents a declarative chart widget.
 */
export function isChartLanguage(lang: string): boolean {
  return (
    lang === 'widget:chart' ||
    lang === 'chart:widget' ||
    lang === 'chart' ||
    lang === 'json:chart'
  )
}

/**
 * Determines whether a code block represents an interactive sandboxed widget
 * (mini-apps, maps, canvas visualizations, or interactive HTML/SVG).
 */
export function isInteractiveWidget(lang: string, code: string): boolean {
  if (
    lang === 'widget:html' ||
    lang === 'html:widget' ||
    lang === 'widget' ||
    lang === 'widget:ui' ||
    lang === 'widget:map' ||
    lang === 'widget:svg' ||
    lang === 'svg'
  ) {
    return true
  }

  if (lang === 'html') {
    const lower = code.toLowerCase()
    return (
      lower.includes('<script') ||
      lower.includes('onclick=') ||
      lower.includes('onchange=') ||
      lower.includes('addeventlistener') ||
      lower.includes('<svg') ||
      lower.includes('<canvas')
    )
  }

  return false
}

/**
 * Resolves a human-readable title for an interactive widget or document snippet.
 * Inspects explicit <title> tag, or detects interactive map markers.
 */
export function resolveWidgetTitle(
  content: string,
  defaultTitle = 'Interactive Widget'
): string {
  if (!content) return defaultTitle
  const match = /<title[^>]*>([^<]+)<\/title>/i.exec(content)
  if (match && match[1]?.trim()) {
    return match[1].trim()
  }
  const lower = content.toLowerCase()
  if (
    lower.includes('<svg') ||
    lower.includes('class="c-map"') ||
    lower.includes('class="map"')
  ) {
    return 'Interactive Map'
  }
  return defaultTitle
}

/**
 * Classifies a code block into a structured widget description.
 */
export function classifyWidget(
  className: string | undefined,
  code: string
): WidgetClassification {
  const language = parseCodeLanguage(className)

  if (isChartLanguage(language)) {
    return {
      kind: 'chart',
      language,
      code,
      title: 'Chart',
    }
  }

  if (isInteractiveWidget(language, code)) {
    const defaultTitle =
      language === 'widget:map' || language === 'svg'
        ? 'Interactive Map'
        : 'Interactive Widget'
    const title = resolveWidgetTitle(code, defaultTitle)

    return {
      kind: 'interactive',
      language,
      code,
      title,
    }
  }

  return {
    kind: 'none',
    language,
    code,
  }
}

/**
 * Inspects a <pre> element's children to determine if it wraps a widget block,
 * so the renderer can bypass default <CodeBlock> wrapping.
 */
export function isWidgetPre(children: unknown): boolean {
  const codeChild = Array.isArray(children) ? children[0] : children
  if (!codeChild || typeof codeChild !== 'object' || !('props' in codeChild)) {
    return false
  }

  const props = (codeChild as { props?: { className?: string; children?: unknown } }).props
  if (!props) return false

  const className = props.className || ''
  const codeText = extractTextFromChildren(props.children)
  const classification = classifyWidget(className, codeText)

  return classification.kind !== 'none'
}

/**
 * Strips outer triple-backtick markdown/md code fence wrappers that some LLMs wrap around responses,
 * and normalizes pseudo-XML widget tags (<widget:html>...</widget>) into markdown code fences.
 */
export function sanitizeMarkdownContent(raw: string): string {
  if (!raw) return ''
  let text = raw
  const match = /^\s*```(?:markdown|md)\s*\n([\s\S]*)$/i.exec(text)
  if (match) {
    text = match[1].replace(/\n```\s*$/, '')
  }

  // Defensively convert pseudo-XML widget tags emitted by LLMs
  // e.g. <widget:html>...</widget> or <widget:chart>...</widget:chart> or <widget>...</widget>
  // into standard markdown code fences (```widget:html ... ```)
  text = text.replace(
    /<widget(?::([a-zA-Z0-9_-]+))?[^>]*>([\s\S]*?)<\/(?:widget(?::[a-zA-Z0-9_-]+)?|widget)>/gi,
    (_match, type, body) => {
      const widgetType = type ? `widget:${type.toLowerCase()}` : 'widget:html'
      const cleanBody = body
        .replace(/^\s*```(?:[a-zA-Z0-9_-]+)?\s*\n?/, '')
        .replace(/\n?```\s*$/, '')
        .trim()
      return `\n\`\`\`${widgetType}\n${cleanBody}\n\`\`\`\n`
    }
  )

  // Also normalize unclosed widget tag at the tail of content (e.g. in-flight stream or truncated EOF)
  if (/<widget(?::[a-zA-Z0-9_-]+)?[^>]*>/i.test(text) && !/<\/(?:widget(?::[a-zA-Z0-9_-]+)?|widget)>/i.test(text)) {
    text = text.replace(
      /<widget(?::([a-zA-Z0-9_-]+))?[^>]*>([\s\S]*)$/i,
      (_match, type, body) => {
        const widgetType = type ? `widget:${type.toLowerCase()}` : 'widget:html'
        const cleanBody = body
          .replace(/^\s*```(?:[a-zA-Z0-9_-]+)?\s*\n?/, '')
          .replace(/\n?```\s*$/, '')
          .trim()
        return `\n\`\`\`${widgetType}\n${cleanBody}\n\`\`\`\n`
      }
    )
  }

  return text.replace(/\n{3,}/g, '\n\n')
}

