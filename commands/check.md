---
description: Compare benchmark results of your changes against the last commit
allowed-tools: Bash, Read, Grep, Glob
---

Run:

```
bash "${CLAUDE_PLUGIN_ROOT}/scripts/perfgate.sh" check
```

It measures the committed code (HEAD) in a separate git worktree (the result is cached per commit), measures the working tree, and re-measures any suspected regression to rule out noise.

Show the user the table. Then:
- For every benchmark marked "✗ slower", find which part of the current diff causes it and propose a fix that keeps the behavior.
- Mention any benchmark marked "✓ faster" in one line.
- If no benchmarks are found, suggest `/perf-gate:init`.
