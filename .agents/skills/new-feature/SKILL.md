---
name: new-feature
description: Start a new task in an isolated Git worktree branched from origin/main so multiple agents can work on the same repo in parallel without conflicts. Use at the beginning of every new feature, fix, or task — before writing any code.
---

# New Feature

Every task gets its own worktree and branch, created from the latest `origin/main`. Never build on `main`, and never reuse another agent's worktree or branch.

## Steps

1. **Sync**: `git fetch origin`.

2. **Scope check**: run `gh pr list` and skim the open PRs' changed files (`gh pr diff <n> --name-only`). If your task needs files another open PR is editing, **stop and ask for direction** instead of proceeding. Also check for uncommitted work in the checkout — another agent may be mid-task.

3. **Name the task**: lowercase-with-hyphens plus a short unique suffix, e.g. `agent-loop-budget-0a3f1`. If `git worktree add` fails because the name exists, pick a different name — never force or reuse.

4. **Create the worktree** from the repo root:

   ```bash
   git worktree add .worktrees/<task-name> \
     -b agent/<task-name> origin/main
   ```

   `.worktrees/` is gitignored so worktrees can never be committed by accident. Always use the `agent/` branch prefix.

5. **Enter and verify**:

   ```bash
   cd .worktrees/<task-name>
   git branch --show-current   # must print agent/<task-name>, not main
   ```

   Then activate the virtualenv and confirm deps are available:

   ```bash
   source .venv/bin/activate   # or the repo's venv path
   python -c "import src"
   ```

   Worktrees do not share virtualenvs with the main checkout — verify before running anything.

## Citrine-Specific Notes

- **Never commit prematurely.** Wait for user verification. This is a hard rule from `AGENTS.md`.
- **Use Conventional Commits.** Body must explain *why* and *impact*, not just *what*.
- **Evals before merge.** For changes to the core loop, run `evals/run_evals.py <model>` before requesting review.
- **Run `pytest tests/` and `ruff check`** in the worktree before any commit.
- **AGENTS.md is read-only.** The `ToolExecutor` sandboxing enforces this — don't attempt to modify it.
- **Shared resources:** Dev-server ports, the SQLite session DB (`citrine.db`), and `.citrine/` memory files are global across worktrees. Confirm a port answers *your* process (`lsof -i :<port>`) before trusting what it serves.

## Cleanup After Merge

```bash
git worktree remove .worktrees/<task-name>
git branch -D agent/<task-name>
```

`-D` is expected: after a squash- or rebase-merge, `-d` refuses even though the work is merged.
