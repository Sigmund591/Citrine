# Evaluation & Benchmarking Harness

Citrine includes an in-tree evaluation harness (`evals/`) for benchmarking models, testing tool-selection accuracy, and measuring agent performance under ablations.

Runs are headless, strictly synchronous across UI/Scribe stubs, and executed inside disposable temporary directories.

---

## Directory Layout

```text
evals/
├── run_evals.py               ← Main test runner with workspace seeding and trace scoring
├── run_model_eval.py          ← Runs the suite against a hard-coded list of local Ollama models and prints a cross-model comparison
├── run_ablations.py           ← Tool-ablation runner comparing performance without specific tools
├── dataset.json               ← Task dataset (9 tasks: tool_schema_compliance, file_tree_navigation, path_resolution)
├── judge.py                   ← `evaluate_trace()`: deterministic scorer, wraps trace_analyzer
├── trace_analyzer.py          ← Parses traces and implements the rubric checks (`score_eval()`)
├── check_prompt_consistency.py← Sends the assembled system prompt to a model and asks it to list contradictions
├── traces/                    ← Created on first run (gitignored): raw traces as {task_id}_{model_slug}.txt
└── results/                   ← Created on first run (gitignored): JSON summaries with category averages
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

This runs three passes across the dataset against the active model:

1. **Baseline:** No changes.
2. **Without Python:** `run_python_snippet` removed from `registry.unlocked_tools`.
3. **Without Filesystem Tools:** `read_file` and `write_file` removed from `registry.unlocked_tools`.

Pass 2 only bites if a run unlocks `run_python_snippet` through a skill, because it is not in the default baseline set.

### 4. Other Scripts

```bash
python evals/run_model_eval.py                    # every model in its MODELS list, then a comparison table
python evals/check_prompt_consistency.py [model]  # defaults to openai/gpt-4o; needs that model's API key
```

---

## Evaluation Architecture

### Headless Execution (`MockUI` & `MockScribe`)

The evaluation runner does not mount Textual or start a FastAPI server. It provides a synchronous `MockUI` satisfying the `AgentUIBridge` interface:

- Captures all tool calls, arguments, and terminal outputs into an in-memory trace.
- Auto-approves Human-in-the-Loop gating requests (`wait_for_approval` returns `"approve"`).
- Silences streaming rendering.

### Workspace Isolation & Seeding

Every eval task runs in a sterile `tempfile.TemporaryDirectory`:

1. **File Seeding:** If a task defines initial files, the runner writes them to disk before invoking the agent.
2. **Directory Tree Injection:** If `seed_file_tree` is present in the task definition, it is pre-populated in `FILE_TREE.md` so the model perceives an existing codebase layout.
3. **Turn Limits:** `run_task()` writes tighter budgets (`turn_max_iterations = 10`, `turn_tool_budget = 8`, `turn_hard_tool_budget = 16`) into `llm.config`. `ReActAgent` reads these three values from the global `agent.*` config (`citrine_config`), not from `llm.config`, so today they have no effect and runs use your `config.yaml` budgets (defaults 20 / 15 / 30). To bound a run, set the `agent.*` keys.

### Artifact Verification & Trace Scoring (`judge.py`)

Once `execute_turn()` finishes, the harness evaluates the result:

`judge.py` is deterministic. There is no LLM judge. It parses the trace and applies `trace_analyzer.score_eval()`:

1. **Physical Artifacts:** Checks that all files listed in `expected_artifacts` exist on disk.
2. **Trace Analysis:** Scans the execution trace for tool calls, successes, errors, crashes, and a delivered `final_answer`.
3. **Rubric Evaluation:** Each criterion present in the task's `rubric` adds one point to the maximum, and the score is the fraction earned. Crashes and runs where every tool call failed are penalized.
4. **Trace Archival:** Saves the complete chronological output to `evals/traces/{task_id}_{model_slug}.txt` for debugging.

---

## Output & Benchmark Reports

When a run completes, summaries are printed to stdout and saved as JSON under `evals/results/{model_slug}_{timestamp}.json`:

```json
{
  "model": "qwen3.5_9b_citrine:latest",
  "timestamp": "20261002_035000",
  "overall_score": 0.875,
  "total_evals": 9,
  "category_averages": {
    "file_tree_navigation": 0.900,
    "path_resolution": 0.850,
    "tool_schema_compliance": 0.875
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
  "category": "tool_schema_compliance",
  "task": "There is a syntax error in src/utils/math.py. Identify and fix it.",
  "seed_files": {
    "src/utils/math.py": "def add(a, b\n    return a + b\n"
  },
  "seed_file_tree": "# LOCAL PROJECT FILE TREE\n...",
  "expected_artifacts": [],
  "rubric": {
    "expected_tools": ["read_file"],
    "expected_actions": ["read"],
    "expect_no_path_confusion": true,
    "expect_final_answer": true
  },
  "rubric_text": "Human-readable description of what a passing run looks like."
}
```

Supported `rubric` keys (see `score_eval()` in `evals/trace_analyzer.py`): `expected_tools`, `expected_actions`, `forbidden_actions`, `expect_recovery`, `expect_no_path_confusion`, `expect_final_answer` (default `true`), and `expected_artifacts`. `rubric_text` is documentation for humans.
