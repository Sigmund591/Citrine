---
name: interactive-widgets
description: "Visual widgets: declarative charts (widget:chart), SVG maps & vector visualizations (widget:html), and sandboxed mini-apps."
version: 1.0.0
author: Citrine Core Team
license: MIT
allowed-tools: []
platforms: [linux, macos, windows]
metadata:
  citrine:
    tags: [Widgets, Charts, Maps, SVG, Visualization, UI, Web, Interactive, Canvas]
---

# Interactive Widgets Skill

Citrine Web UI renders visual widgets directly inside chat turns using two dedicated code fence formats:
1. `widget:chart` — Declarative JSON charts rendered via responsive SVG (line, bar, area).
2. `widget:html` — Sandboxed, isolated HTML/CSS/JS iframes for interactive vector maps, calculators, timers, and reactive mini-apps.

---

## 1. Code Fence Contract

Widgets must **always** be enclosed in standard triple-backtick markdown code blocks.
Never emit pseudo-XML tags like `<widget>` or `<widget:html>`.

```markdown
```widget:chart
{ ...JSON chart specification... }
```

```widget:html
<!-- ...Self-contained HTML/CSS/JS or inline SVG... -->
```
```

---

## 2. Declarative Charts (`widget:chart`)

Use `widget:chart` for numerical trends, categorical comparisons, and time series.
The payload must be valid JSON adhering to this schema:

### JSON Specification Schema

| Field | Type | Description |
|---|---|---|
| `type` | `"line"` \| `"bar"` \| `"area"` | Chart visualization type |
| `title` | `string` | Display title shown in the chart header |
| `xAxis` | `string[]` | Labels for each data point along the horizontal axis |
| `yAxisLabel` | `string` (optional) | Label for the vertical axis (e.g. `"Latency (ms)"`) |
| `series` | `Array<{ name: string, data: number[], color?: string }>` | One or more data series. Values must be pure JSON numbers |

### Example: Multi-Series Line Chart

````markdown
```widget:chart
{
  "type": "line",
  "title": "Token Throughput by Provider",
  "xAxis": ["00:00", "04:00", "08:00", "12:00", "16:00", "20:00"],
  "yAxisLabel": "Tokens / Sec",
  "series": [
    {
      "name": "Local Ollama (9B)",
      "data": [42.5, 45.1, 41.8, 48.0, 46.2, 47.5]
    },
    {
      "name": "Cloud API",
      "data": [112.0, 118.4, 95.2, 124.0, 105.3, 119.8]
    }
  ]
}
```
````

### Example: Bar Chart

````markdown
```widget:chart
{
  "type": "bar",
  "title": "Model Latency Comparison (TTFT)",
  "xAxis": ["Mistral 7B", "Llama 3 8B", "Qwen 2.5 7B", "Gemma 2 9B"],
  "yAxisLabel": "Time to First Token (ms)",
  "series": [
    {
      "name": "Cold Start",
      "data": [320, 290, 410, 360]
    },
    {
      "name": "Warm Cache",
      "data": [85, 78, 110, 92]
    }
  ]
}
```
````

---

## 3. Interactive Maps & Vector Visualizations (`widget:html`)

Use `widget:html` (or `widget:map`) to render styled vector maps, network graphs, schematics, and geospatial routes.
Always build maps with inline SVG so they are self-contained and render crisply at any scale.

### Vector Map Checklist
1. **Responsive Viewport:** Use `viewBox="0 0 W H"` on the `<svg>` and set `width: 100%; height: auto; display: block;`.
2. **Container Boundaries:** Wrap the SVG in a container with `max-width: 100%`, `box-sizing: border-box`, and clean padding.
3. **Legends and Labels:** Include a styled legend box (`<g>` or HTML overlay) explaining markers and color encodings.
4. **Theme Tokens:** Inherit theme variables (e.g. `var(--c-text)`, `var(--c-accent)`) or define a cohesive historical/topographic palette.

### Complete Map Template

````markdown
```widget:html
<style>
  .map-wrapper {
    font-family: system-ui, -apple-system, sans-serif;
    background: var(--c-surface, #1e2029);
    border: 1px solid var(--c-rule, #2d3142);
    border-radius: 10px;
    padding: 16px;
    max-width: 100%;
    margin: 0 auto;
    color: var(--c-text, #e8eaf0);
  }
  .map-header {
    margin-bottom: 12px;
    text-align: center;
  }
  .map-title {
    font-size: 16px;
    font-weight: 600;
    color: var(--c-text-bright, #ffffff);
    margin: 0;
  }
  .map-subtitle {
    font-size: 11px;
    color: var(--c-accent, #38bdf8);
    margin-top: 2px;
  }
  .map-svg {
    width: 100%;
    height: auto;
    display: block;
    border-radius: 6px;
    background: #0f172a;
  }
  .route-line {
    stroke: var(--c-accent, #38bdf8);
    stroke-width: 3.5;
    fill: none;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .node-start { fill: #22c55e; stroke: #ffffff; stroke-width: 1.5; }
  .node-end   { fill: #f59e0b; stroke: #ffffff; stroke-width: 1.5; }
  .node-way   { fill: #38bdf8; stroke: #ffffff; stroke-width: 1.2; }
  .node-label { font-size: 10px; fill: #f8fafc; font-weight: 500; }
  .legend {
    display: flex;
    justify-content: center;
    gap: 16px;
    margin-top: 12px;
    font-size: 11px;
  }
  .legend-item { display: flex; align-items: center; gap: 6px; }
  .legend-dot { width: 8px; height: 8px; border-radius: 50%; }
</style>

<div class="map-wrapper">
  <div class="map-header">
    <h3 class="map-title">Route Visualization: Ancient Via Appia</h3>
    <div class="map-subtitle">Rome to Capua (130 Roman Miles)</div>
  </div>

  <svg class="map-svg" viewBox="0 0 600 320" xmlns="http://www.w3.org/2000/svg">
    <!-- Base Coastline & Geography -->
    <path d="M 0 220 Q 150 180 300 240 T 600 210 L 600 320 L 0 320 Z" fill="#1e293b" />
    <text x="420" y="270" font-size="10" fill="#64748b" font-style="italic">Tyrrhenian Sea</text>

    <!-- Route Path -->
    <path class="route-line" d="M 120 90 Q 200 130 280 140 T 450 180" />

    <!-- Waypoints -->
    <circle cx="120" cy="90" r="6" class="node-start" />
    <text x="105" y="75" class="node-label">Rome (Forum)</text>

    <circle cx="280" cy="140" r="4.5" class="node-way" />
    <text x="270" y="125" class="node-label">Terracina</text>

    <circle cx="450" cy="180" r="6" class="node-end" />
    <text x="440" y="165" class="node-label">Capua</text>
  </svg>

  <div class="legend">
    <div class="legend-item"><span class="legend-dot" style="background:#22c55e"></span> Start</div>
    <div class="legend-item"><span class="legend-dot" style="background:#38bdf8"></span> Waypoint</div>
    <div class="legend-item"><span class="legend-dot" style="background:#f59e0b"></span> Destination</div>
  </div>
</div>
```
````

---

## 4. Interactive Mini-Apps & Timers (`widget:html`)

Use `widget:html` for interactive mini-applications: stopwatches, calculators, interactive sliders, simulation models, and unit converters.

### Layout Stability & Zero-Jitter Rules
Citrine executes widgets in an isolated sandboxed iframe (`srcDoc`) with automated height detection. To avoid circular height oscillation loops and visual shaking:

1. **Tabular Numerals:** Always set `font-variant-numeric: tabular-nums` or `font-feature-settings: "tnum"` on numbers and timer counters. Proportional font numerals change width when digits change (e.g. `1` vs `8`), triggering jitter.
2. **Floor Integer Seconds:** Always compute display seconds with `Math.floor(s % 60)`. Never format raw unfloored floating point numbers (e.g. `1.153409`).
3. **Two-Digit Padding:** Format minutes and seconds with `String(v).padStart(2, '0')`.
4. **No Fixed 100vh:** Do not use `height: 100vh` or `min-height: 100%` on top-level elements, as it causes circular height feedback loops with the parent iframe. Use `height: auto` and natural padding.
5. **No External CDNs:** Everything must be self-contained in standard HTML/CSS/JS. Do not include external `<script src="...">` tags.

### Complete Interactive Mini-App Template (Stopwatch)

````markdown
```widget:html
<style>
  .app-card {
    font-family: system-ui, -apple-system, sans-serif;
    background: var(--c-surface, #1e2029);
    border: 1px solid var(--c-rule, #2d3142);
    border-radius: 12px;
    padding: 18px;
    max-width: 380px;
    margin: 0 auto;
    text-align: center;
    color: var(--c-text, #e8eaf0);
    box-sizing: border-box;
  }
  .display {
    font-size: 40px;
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    font-feature-settings: "tnum";
    color: var(--c-accent, #38bdf8);
    margin: 12px 0 16px 0;
    letter-spacing: 1px;
  }
  .actions {
    display: flex;
    justify-content: center;
    gap: 8px;
  }
  button {
    font-family: inherit;
    font-size: 13px;
    font-weight: 500;
    padding: 8px 16px;
    border-radius: 6px;
    border: 1px solid transparent;
    cursor: pointer;
    transition: opacity 0.15s ease;
  }
  button:hover { opacity: 0.9; }
  .btn-primary { background: var(--c-accent, #38bdf8); color: #000; }
  .btn-secondary { background: var(--c-bg, #14161f); border-color: var(--c-rule, #2d3142); color: var(--c-text, #e8eaf0); }
</style>

<div class="app-card">
  <div style="font-size: 13px; font-weight: 500; color: var(--c-text-bright, #fff)">Timer</div>
  <div id="time" class="display">00:00</div>
  <div class="actions">
    <button id="toggleBtn" class="btn-primary" onclick="toggle()">Start</button>
    <button class="btn-secondary" onclick="reset()">Reset</button>
  </div>
</div>

<script>
  let seconds = 0;
  let timer = null;

  function update() {
    const m = Math.floor(seconds / 60);
    const s = Math.floor(seconds % 60);
    document.getElementById('time').textContent =
      String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
  }

  function toggle() {
    const btn = document.getElementById('toggleBtn');
    if (timer) {
      clearInterval(timer);
      timer = null;
      btn.textContent = 'Start';
    } else {
      timer = setInterval(() => {
        seconds++;
        update();
      }, 1000);
      btn.textContent = 'Pause';
    }
  }

  function reset() {
    if (timer) { clearInterval(timer); timer = null; }
    document.getElementById('toggleBtn').textContent = 'Start';
    seconds = 0;
    update();
  }
</script>
```
````

---

## 5. Citrine Theme Tokens Reference

Citrine automatically injects the active host theme's colors into the iframe `:root` as CSS variables. Always use these variables so widgets seamlessly inherit both light and dark themes:

| Variable | Description | Typical Dark Value |
|---|---|---|
| `--c-bg` | Main workspace background | `#12131a` |
| `--c-surface` | Card / elevated container surface | `#1a1c26` |
| `--c-text` | Primary body text | `#e2e8f0` |
| `--c-text-bright` | High-contrast headings and emphasis | `#ffffff` |
| `--c-accent` | Active interactive accent | `#38bdf8` or `#f59e0b` |
| `--c-primary` | Primary brand color | `#6366f1` |
| `--c-rule` | Borders and dividers | `#2d3142` |

---

## 6. Response Quality Guideline

Visual widgets provide immediate clarity, but must never stand alone without context.
**Always follow any visual widget with a concise analytical summary** in your markdown response:
- Highlight key takeaways, inflection points, or next steps.
- Explain trade-offs or notable anomalies visible in the chart or map.
