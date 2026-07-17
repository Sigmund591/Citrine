# Citrine v0.2.0
# evals/run_model_eval.py
# Version: 1
# Purpose: Run the full eval suite against all available local models
#          and produce a comparison report.

import asyncio
import json
import sys
from pathlib import Path
from datetime import datetime

# Add the project root to the python path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evals.run_evals import main as run_evals

# Local Citrine-tuned models available via Ollama
MODELS = [
    "qwen35_9b_citrine:latest",
    "gemma4_12b_citrine:latest",
    "ornith_9b_citrine:latest",
]


async def run_all():
    all_reports = {}

    for model in MODELS:
        print(f"\n\n{'#'*70}")
        print(f"# MODEL: {model}")
        print(f"{'#'*70}\n")

        try:
            report = await run_evals(model_name=model)
            all_reports[model] = report
        except Exception as e:
            print(f"\n  MODEL FAILED: {e}")
            all_reports[model] = {"error": str(e), "overall_score": 0.0}

    # Comparison summary
    print(f"\n\n{'='*70}")
    print(f"CROSS-MODEL COMPARISON")
    print(f"{'='*70}\n")

    # Header
    print(f"{'Eval Task':<25}", end="")
    for model in MODELS:
        short = model.split("_citrine")[0].replace("_", " ")
        print(f"  {short:>15}", end="")
    print()
    print("-" * (25 + 17 * len(MODELS)))

    # Collect all task IDs
    all_task_ids = set()
    for report in all_reports.values():
        if isinstance(report, dict) and "results" in report:
            all_task_ids.update(report["results"].keys())

    for tid in sorted(all_task_ids):
        print(f"{tid:<25}", end="")
        for model in MODELS:
            report = all_reports.get(model, {})
            results = report.get("results", {}) if isinstance(report, dict) else {}
            task_result = results.get(tid, {})
            score = task_result.get("score", "N/A")
            if isinstance(score, (int, float)):
                icon = "✓" if score >= 0.8 else ("~" if score >= 0.5 else "✗")
                print(f"  {icon} {score:>10.1%}", end="")
            else:
                print(f"  {'N/A':>12}", end="")
        print()

    # Category averages
    print(f"\n{'Category Avg':<25}", end="")
    print()
    all_categories = set()
    for report in all_reports.values():
        if isinstance(report, dict) and "category_averages" in report:
            all_categories.update(report["category_averages"].keys())

    for cat in sorted(all_categories):
        print(f"  {cat:<23}", end="")
        for model in MODELS:
            report = all_reports.get(model, {})
            avgs = report.get("category_averages", {}) if isinstance(report, dict) else {}
            avg = avgs.get(cat, "N/A")
            if isinstance(avg, (int, float)):
                print(f"  {avg:>12.1%}", end="")
            else:
                print(f"  {'N/A':>12}", end="")
        print()

    # Overall
    print(f"\n  {'OVERALL':<23}", end="")
    for model in MODELS:
        report = all_reports.get(model, {})
        overall = report.get("overall_score", "N/A") if isinstance(report, dict) else "N/A"
        if isinstance(overall, (int, float)):
            print(f"  {overall:>12.1%}", end="")
        else:
            print(f"  {'N/A':>12}", end="")
    print()

    # Save comparison report
    results_dir = Path(__file__).parent / "results"
    results_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    comparison_file = results_dir / f"comparison_{timestamp}.json"
    comparison_file.write_text(
        json.dumps(all_reports, indent=2), encoding="utf-8"
    )
    print(f"\nComparison saved to: {comparison_file}")


if __name__ == "__main__":
    # Allow running a subset of models via CLI
    if len(sys.argv) > 1:
        MODELS = sys.argv[1:]
        print(f"Running subset: {MODELS}")

    asyncio.run(run_all())
