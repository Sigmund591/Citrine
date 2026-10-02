# Evaluation & Benchmarking Harness

Citrine includes an in-tree evaluation harness (`evals/`) for benchmarking models, testing tool-selection accuracy, and measuring agent performance under ablations.

Runs are headless, strictly synchronous across UI/Scribe stubs, and executed inside disposable temporary directories.

---

## Directory Layout

```text
evals/
├── run_evals.py               ← Main test runner with workspace seeding and trace scoring
├── run_model_eval.py          ← Standalone single-model benchmark launcher
├── run_ablations.py           ← Tool-ablation runner comparing performance without specific tools
├── dataset.json               ← Task dataset with prompts, rubrics, and expected artifacts
├── judge.py                   ← Trace evaluation engine and rubric scorer
├── trace_analyzer.py          ← Diagnostic parser for execution traces and tool stats
├── check_prompt_consistency.py← Asserts prompt boundary tags and system template integrity
├── traces/                    ← Saved raw execution traces (*.txt) per task and model
└── results/                   ← JSON benchmark summaries with category averages
```

---

## Running Evaluations

### 1. Default Active Model

Run the full test suite against the model currently configured in `.citrine/config.yaml`:

```bash
python evals/run_evals.py
```

### 2. Specific Target Model

Target any local Ollama model or remote provider directly from the command line:

```bash
# Test local Ollama model
python evals/run_evals.py qwen3.5_9b_citrine:latest

# Test hosted model via OpenRouter
python evals/run_evals.py openrouter/anthropic/claude-sonnet-4.5
```

### 3. Running Ablations

To measure how much agent performance degrades when specific capabilities are disabled:

```bash
python evals/run_ablations.py
```

This runs three passes across the dataset:

1. **Baseline:** All tools unlocked.
2. **Without Python:** `run_python_snippet` disabled.
3. **Without Filesystem Tools:** `read_file` and `write_file` disabled.

---

## Evaluation Architecture

### Headless Execution (`MockUI` & `MockScribe`)

The evaluation runner does not mount Textual or start a FastAPI server. It provides a synchronous `MockUI` satisfying the `AgentUIBridge` interface:

- Captures all tool calls, arguments, and terminal outputs into an in-memory trace.
- Auto-approves Human-in-the-Loop gating requests.
- Silences streaming rendering.

### Workspace Isolation & Seeding

Every eval task runs in a sterile `tempfile.TemporaryDirectory`:

1. **File Seeding:** If a task defines initial files, the runner writes them to disk before invoking the agent.
2. **Directory Tree Injection:** If `seed_file_tree` is present in the task definition, it is pre-populated in `FILE_TREE.md` so the model perceives an existing codebase layout.
3. **Turn Limits:** To keep runs fast and bound costs, the harness enforces tighter budgets than interactive mode:
   - `turn_max_iterations = 10`
   - `turn_tool_budget = 8`
   - `turn_hard_tool_budget = 16`

### Artifact Verification & Trace Scoring (`judge.py`)

Once `execute_turn()` finishes, the harness evaluates the result:

1. **Physical Artifacts:** Checks that all files listed in `expected_artifacts` exist on disk.
2. **Trace Analysis:** Scans the execution trace for tool count, successes, and errors.
3. **Rubric Evaluation:** Matches actions against task rubrics (e.g. verifying that edits were surgical rather than blind overwrites).
4. **Trace Archival:** Saves the complete chronological output to `evals/traces/{task_id}_{model_slug}.txt` for debugging.

---

## Output & Benchmark Reports

When a run completes, summaries are printed to stdout and saved as JSON under `evals/results/{model_slug}_{timestamp}.json`:

```json
{
  "model": "qwen3.5_9b_citrine:latest",
  "timestamp": "20261002_035000",
  "overall_score": 0.875,
  "total_evals": 12,
  "category_averages": {
    "coding": 0.900,
    "reasoning": 0.850,
    "tool_selection": 0.875
  },
  "results": { ... }
}
```

---

## Adding Benchmark Tasks (`dataset.json`)

To add a new benchmark case, append an entry to `evals/dataset.json`:

```json
{
  "id": "fix_syntax_error",
  "category": "coding",
  "task_prompt": "There is a syntax error in src/utils/math.py. Identify and fix it.",
  "seed_files": {
    "src/utils/math.py": "def add(a, b\n    return a + b\n"
  },
  "seed_file_tree": "src/\n  utils/\n    math.py\n",
  "expected_artifacts": [
    "src/utils/math.py"
  ],
  "rubric": {
    "must_call": ["read_file", "multi_edit"],
    "must_not_call": ["write_file"],
    "min_score": 1.0
  }
}
```
