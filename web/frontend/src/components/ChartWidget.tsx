// Citrine Web UI — ChartWidget Component
// Declarative SVG chart renderer for line, bar, and area charts.
// Resilient number parsing (handles "$44M", "15k", etc.) and guarded SVG coordinates.

import { useState, useMemo, useCallback } from 'react'

interface ChartSeries {
  name: string
  data: number[]
  color?: string
}

interface NormalizedChartData {
  type: 'line' | 'bar' | 'area'
  title: string
  xAxis: string[]
  yAxisLabel?: string
  series: ChartSeries[]
}

const PALETTE = [
  '#7aa2f7', // accent (blue)
  '#ff9e64', // primary (orange)
  '#9ece6a', // success (green)
  '#bb9af7', // thinking (purple)
  '#e0af68', // warning (yellow)
  '#f7768e', // danger (red)
  '#2ac3de', // cyan
]

/**
 * Resiliently parses numbers, including "$44M", "15.3M", "10,000", "75%".
 */
function parseFlexibleNumber(val: any): number {
  if (typeof val === 'number') return isNaN(val) ? 0 : val
  if (!val) return 0
  const str = String(val).trim().replace(/[~*$%]/g, '').replace(/,/g, '')
  const match = /^([-+]?[0-9]*\.?[0-9]+)\s*([kmb])?$/i.exec(str)
  if (match) {
    let num = parseFloat(match[1])
    if (isNaN(num)) return 0
    const suffix = (match[2] || '').toLowerCase()
    if (suffix === 'k') num *= 1_000
    if (suffix === 'm') num *= 1_000_000
    if (suffix === 'b') num *= 1_000_000_000
    return num
  }
  const parsed = parseFloat(str)
  return isNaN(parsed) ? 0 : parsed
}

/**
 * Strips common LLM syntax anomalies before JSON parsing:
 * - Unquoted tilde approximation marks on numbers: e.g. [~20, 44, ~20] -> [20, 44, 20]
 * - Inner markdown code fences
 * - Single-line comments (// ...)
 * - Trailing commas before } or ]
 */
function cleanLooseJson(raw: string): string {
  let s = raw.trim()
  s = s.replace(/^```(?:json|chart|widget:chart)?\s*/i, '').replace(/```\s*$/i, '')
  s = s.replace(/\/\/.*$/gm, '')
  s = s.replace(/~([0-9.]+)/g, '$1')
  s = s.replace(/,\s*([}\]])/g, '$1')
  return s
}

/**
 * Formats large numbers for display (e.g. 44000000 -> 44M).
 */
function formatNumberDisplay(num: number): string {
  if (Math.abs(num) >= 1_000_000_000) {
    return (num / 1_000_000_000).toFixed(1).replace(/\.0$/, '') + 'B'
  }
  if (Math.abs(num) >= 1_000_000) {
    return (num / 1_000_000).toFixed(1).replace(/\.0$/, '') + 'M'
  }
  if (Math.abs(num) >= 1_000) {
    return (num / 1_000).toFixed(1).replace(/\.0$/, '') + 'k'
  }
  return Number.isInteger(num) ? String(num) : num.toFixed(1)
}

function normalizeChartSpec(rawJson: string): NormalizedChartData | null {
  try {
    if (!rawJson || !rawJson.trim()) return null
    let parsed: any = null
    try {
      parsed = JSON.parse(rawJson)
    } catch {
      parsed = JSON.parse(cleanLooseJson(rawJson))
    }
    if (!parsed || typeof parsed !== 'object') return null

    // Format A: Chart.js format ({ type, data: { labels, datasets: [{ label, data }] } })
    if (parsed.data && Array.isArray(parsed.data.datasets)) {
      const type = String(parsed.type || 'line').toLowerCase()
      const xAxis = Array.isArray(parsed.data.labels) ? parsed.data.labels : []
      const series: ChartSeries[] = parsed.data.datasets.map((ds: any, idx: number) => ({
        name: String(ds?.label || `Series ${idx + 1}`),
        data: Array.isArray(ds?.data) ? ds.data.map(parseFlexibleNumber) : [],
        color: ds?.borderColor || ds?.backgroundColor || PALETTE[idx % PALETTE.length],
      }))
      return {
        type: type === 'bar' ? 'bar' : type === 'area' ? 'area' : 'line',
        title: String(parsed.options?.title?.text || parsed.title || 'Data Visualization'),
        xAxis: xAxis.map(String),
        yAxisLabel: parsed.options?.scales?.y?.title?.text || parsed.yAxis,
        series,
      }
    }

    // Format B: Simple format ({ type, title, xAxis | labels, series: [{ name, data }] })
    const type = String(parsed.type || 'line').toLowerCase()
    const rawXAxis = parsed.xAxis || parsed.labels || []
    const xAxis = Array.isArray(rawXAxis) ? rawXAxis.map(String) : []
    const rawSeries = parsed.series || parsed.datasets || []

    let series: ChartSeries[] = []
    if (Array.isArray(rawSeries)) {
      series = rawSeries.map((s: any, idx: number) => {
        if (typeof s === 'object' && s !== null) {
          return {
            name: String(s.name || s.label || `Series ${idx + 1}`),
            data: Array.isArray(s.data) ? s.data.map(parseFlexibleNumber) : [],
            color: s.color || PALETTE[idx % PALETTE.length],
          }
        }
        return {
          name: `Series ${idx + 1}`,
          data: [parseFlexibleNumber(s)],
          color: PALETTE[idx % PALETTE.length],
        }
      })
    }

    if (series.length === 0) return null

    return {
      type: type === 'bar' ? 'bar' : type === 'area' ? 'area' : 'line',
      title: String(parsed.title || 'Data Visualization'),
      xAxis,
      yAxisLabel: parsed.yAxis || parsed.yAxisLabel,
      series,
    }
  } catch {
    return null
  }
}

export default function ChartWidget({ specJson }: { specJson: string }) {
  const [hoverIndex, setHoverIndex] = useState<number | null>(null)
  const [showRaw, setShowRaw] = useState<boolean>(false)
  const [copied, setCopied] = useState<boolean>(false)

  const chart = useMemo(() => normalizeChartSpec(specJson), [specJson])

  const handleCopy = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(specJson)
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      // Ignore
    }
  }, [specJson])

  if (!chart || chart.series.length === 0) {
    return (
      <div className="my-2.5 p-3 rounded-lg border border-rule-subtle bg-bg/60 text-dim text-xs font-mono">
        <div className="flex items-center gap-2 mb-1.5 text-warning font-semibold">
          <span>⧫</span>
          <span>Chart Specification (Pending or Incomplete)</span>
        </div>
        <pre className="text-dim text-[11px] whitespace-pre-wrap break-words max-h-[160px] overflow-y-auto">
          {specJson}
        </pre>
      </div>
    )
  }

  const maxSeriesLength = Math.max(0, ...chart.series.map((s) => s.data.length))
  const xCount = Math.max(chart.xAxis.length, maxSeriesLength, 1)

  // Ensure xAxis labels match xCount
  const resolvedXAxis = Array.from({ length: xCount }, (_, i) => {
    return chart.xAxis[i] || `Point ${i + 1}`
  })

  // Detect long labels to angle them and prevent horizontal collisions
  const hasLongLabels = resolvedXAxis.some((l) => l.length > 8)
  const shouldRotate = hasLongLabels && xCount > 3

  // Dimensions & bounds calculation
  const width = 640
  const height = shouldRotate ? 310 : 280
  const padding = {
    top: 30,
    right: 30,
    bottom: shouldRotate ? 65 : 45,
    left: 60,
  }
  const plotWidth = Math.max(width - padding.left - padding.right, 50)
  const plotHeight = Math.max(height - padding.top - padding.bottom, 50)

  // Calculate min & max Y safely
  const allValues = chart.series.flatMap((s) => s.data.filter((v) => typeof v === 'number' && !isNaN(v)))
  const rawMinY = allValues.length > 0 ? Math.min(...allValues) : 0
  const rawMaxY = allValues.length > 0 ? Math.max(...allValues) : 100

  // Standardize Y range starting at 0 if min is >= 0
  const minY = rawMinY >= 0 ? 0 : Math.floor(rawMinY * 1.1)
  const maxY = rawMaxY === minY ? minY + 10 : Math.ceil(rawMaxY * 1.1)
  const rangeY = maxY - minY || 1

  // Safe coordinate helpers (never return NaN)
  const getX = (index: number): number => {
    if (xCount <= 1) return padding.left + plotWidth / 2
    const safeIndex = Math.min(Math.max(index, 0), xCount - 1)
    return padding.left + (safeIndex / (xCount - 1)) * plotWidth
  }

  const getY = (val: number): number => {
    const safeVal = typeof val === 'number' && !isNaN(val) ? val : minY
    const ratio = Math.min(Math.max((safeVal - minY) / rangeY, 0), 1)
    return padding.top + plotHeight - ratio * plotHeight
  }

  // Y-axis ticks (4 divisions)
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((pct) => {
    const val = minY + pct * rangeY
    return {
      label: formatNumberDisplay(val),
      y: padding.top + plotHeight - pct * plotHeight,
    }
  })

  return (
    <div className="my-3.5 w-full rounded-xl border border-rule bg-surface/70 shadow-md overflow-hidden animate-fade-in">
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-2 bg-surface border-b border-rule/70 text-xs select-none">
        <div className="flex items-center gap-2">
          <div className="w-2 h-2 rounded-full bg-primary animate-pulse-subtle" />
          <span className="font-mono text-[11px] text-primary tracking-wide font-medium">
            {chart.title}
          </span>
        </div>

        <div className="flex items-center gap-1.5 text-dim">
          <button
            type="button"
            onClick={() => setShowRaw(!showRaw)}
            title={showRaw ? 'View Chart' : 'View Spec JSON'}
            className={`px-2 py-0.5 text-[11px] font-mono rounded transition-colors duration-150 cursor-pointer ${
              showRaw
                ? 'bg-primary/20 text-primary border border-primary/40'
                : 'hover:text-text-bright hover:bg-surface-hover border border-transparent'
            }`}
          >
            {showRaw ? 'Chart' : '{ } Data'}
          </button>

          <button
            type="button"
            onClick={handleCopy}
            title="Copy spec JSON"
            className="p-1 hover:text-text-bright hover:bg-surface-hover rounded transition-colors duration-150 cursor-pointer"
          >
            {copied ? (
              <svg className="w-3.5 h-3.5 text-success" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <polyline points="20 6 9 17 4 12" />
              </svg>
            ) : (
              <svg className="w-3.5 h-3.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="9" y="9" width="13" height="13" rx="2" ry="2" />
                <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
              </svg>
            )}
          </button>
        </div>
      </div>

      {showRaw ? (
        <pre className="p-3 text-xs font-mono text-dim leading-relaxed whitespace-pre-wrap break-words max-h-[350px] overflow-y-auto bg-bg/60">
          {specJson}
        </pre>
      ) : (
        <div className="p-3">
          {/* Series Legend */}
          <div className="flex flex-wrap items-center gap-3 mb-2 px-2 text-xs font-mono select-none">
            {chart.series.map((s, idx) => (
              <div key={idx} className="flex items-center gap-1.5">
                <span
                  className="w-2.5 h-2.5 rounded-sm"
                  style={{ backgroundColor: s.color || PALETTE[idx % PALETTE.length] }}
                />
                <span className="text-dim text-[11px]">{s.name}</span>
              </div>
            ))}
          </div>

          {/* SVG Canvas */}
          <div className="relative w-full overflow-hidden">
            <svg
              viewBox={`0 0 ${width} ${height}`}
              className="w-full h-auto max-h-[320px] select-none"
              onMouseLeave={() => setHoverIndex(null)}
            >
              {/* Background Gridlines & Y-labels */}
              {yTicks.map((tick, i) => (
                <g key={`ytick-${i}`}>
                  <line
                    x1={padding.left}
                    y1={tick.y}
                    x2={width - padding.right}
                    y2={tick.y}
                    stroke="rgba(255,255,255,0.06)"
                    strokeDasharray="3 3"
                  />
                  <text
                    x={padding.left - 8}
                    y={tick.y + 3.5}
                    textAnchor="end"
                    fill="rgba(192,202,245,0.45)"
                    fontSize="10"
                    fontFamily="monospace"
                  >
                    {tick.label}
                  </text>
                </g>
              ))}

              {/* X-axis labels */}
              {resolvedXAxis.map((label, idx) => {
                const x = getX(idx)
                const displayLabel = shouldRotate && label.length > 20
                  ? label.slice(0, 18) + '…'
                  : label

                if (shouldRotate) {
                  return (
                    <text
                      key={`xlabel-${idx}`}
                      x={x}
                      y={height - 20}
                      transform={`rotate(-28, ${x}, ${height - 20})`}
                      textAnchor="end"
                      fill={hoverIndex === idx ? '#c0caf5' : 'rgba(192,202,245,0.55)'}
                      fontSize="9.5"
                      fontFamily="monospace"
                    >
                      {displayLabel}
                    </text>
                  )
                }

                return (
                  <text
                    key={`xlabel-${idx}`}
                    x={x}
                    y={height - 12}
                    textAnchor="middle"
                    fill={hoverIndex === idx ? '#c0caf5' : 'rgba(192,202,245,0.5)'}
                    fontSize="10"
                    fontFamily="monospace"
                  >
                    {displayLabel}
                  </text>
                )
              })}

              {/* Hover Column Guide */}
              {hoverIndex !== null && (
                <line
                  x1={getX(hoverIndex)}
                  y1={padding.top}
                  x2={getX(hoverIndex)}
                  y2={padding.top + plotHeight}
                  stroke="rgba(122,162,247,0.4)"
                  strokeWidth="1.5"
                  strokeDasharray="2 2"
                />
              )}

              {/* Bar Chart rendering */}
              {chart.type === 'bar' && (
                <g>
                  {resolvedXAxis.map((_, colIdx) => {
                    const colWidth = (plotWidth / xCount) * 0.75
                    const colLeft = padding.left + (colIdx / xCount) * plotWidth + (plotWidth / xCount - colWidth) / 2
                    const barWidth = colWidth / Math.max(chart.series.length, 1)

                    return (
                      <g key={`bar-col-${colIdx}`}>
                        {chart.series.map((s, sIdx) => {
                          const val = s.data[colIdx] ?? 0
                          const y = getY(val)
                          const zeroY = getY(0)
                          const barHeight = Math.abs(zeroY - y)
                          const barTop = Math.min(y, zeroY)
                          const barX = colLeft + sIdx * barWidth
                          const color = s.color || PALETTE[sIdx % PALETTE.length]

                          return (
                            <rect
                              key={`bar-${sIdx}-${colIdx}`}
                              x={barX}
                              y={barTop}
                              width={Math.max(barWidth - 1, 2)}
                              height={Math.max(barHeight, 1)}
                              fill={color}
                              opacity={hoverIndex === null || hoverIndex === colIdx ? 0.9 : 0.4}
                              rx={2}
                              className="transition-opacity duration-150"
                            />
                          )
                        })}
                      </g>
                    )
                  })}
                </g>
              )}

              {/* Line & Area Chart rendering */}
              {(chart.type === 'line' || chart.type === 'area') &&
                chart.series.map((s, sIdx) => {
                  if (!s.data || s.data.length === 0) return null
                  const color = s.color || PALETTE[sIdx % PALETTE.length]
                  const points = s.data.map((val, i) => `${getX(i)},${getY(val)}`).join(' ')

                  // Closed area polygon
                  const areaPoints = [
                    `${getX(0)},${getY(0)}`,
                    ...s.data.map((val, i) => `${getX(i)},${getY(val)}`),
                    `${getX(s.data.length - 1)},${getY(0)}`,
                  ].join(' ')

                  return (
                    <g key={`series-${sIdx}`}>
                      {chart.type === 'area' && (
                        <polygon
                          points={areaPoints}
                          fill={color}
                          fillOpacity={0.15}
                        />
                      )}
                      <polyline
                        points={points}
                        fill="none"
                        stroke={color}
                        strokeWidth="2.5"
                        strokeLinecap="round"
                        strokeLinejoin="round"
                      />
                      {/* Data Dots */}
                      {s.data.map((val, i) => (
                        <circle
                          key={`dot-${sIdx}-${i}`}
                          cx={getX(i)}
                          cy={getY(val)}
                          r={hoverIndex === i ? 5 : 3}
                          fill={color}
                          stroke="#1a1b2e"
                          strokeWidth="1.5"
                          className="transition-all duration-150"
                        />
                      ))}
                    </g>
                  )
                })}

              {/* Transparent Hover Hitboxes */}
              {resolvedXAxis.map((_, idx) => {
                const boxWidth = plotWidth / (xCount || 1)
                const boxX = getX(idx) - boxWidth / 2

                return (
                  <rect
                    key={`hitbox-${idx}`}
                    x={Math.max(boxX, padding.left)}
                    y={padding.top}
                    width={boxWidth}
                    height={plotHeight}
                    fill="transparent"
                    className="cursor-crosshair"
                    onMouseEnter={() => setHoverIndex(idx)}
                  />
                )
              })}
            </svg>

            {/* Hover Tooltip Overlay */}
            {hoverIndex !== null && (
              <div
                className="absolute top-2 right-2 bg-surface/95 border border-rule-subtle rounded-lg px-2.5 py-1.5 shadow-lg text-[11px] font-mono pointer-events-none backdrop-blur-sm animate-fade-in"
              >
                <div className="text-text-bright font-semibold mb-1">
                  {resolvedXAxis[hoverIndex] || `Index ${hoverIndex + 1}`}
                </div>
                {chart.series.map((s, idx) => (
                  <div key={idx} className="flex items-center justify-between gap-3 text-dim">
                    <span className="flex items-center gap-1.5">
                      <span
                        className="w-2 h-2 rounded-full"
                        style={{ backgroundColor: s.color || PALETTE[idx % PALETTE.length] }}
                      />
                      <span>{s.name}:</span>
                    </span>
                    <span className="font-semibold text-text">
                      {s.data[hoverIndex] !== undefined ? formatNumberDisplay(s.data[hoverIndex]) : '—'}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
