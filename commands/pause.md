---
description: Turn the perf-gate check off or back on for this project
argument-hint: "[on|off]"
allowed-tools: Bash
---

The user wants perf-gate turned `$ARGUMENTS` for this project (if empty, toggle it).
The gate is off when `.claude/perf-gate.off` exists.

- Off: `mkdir -p .claude && touch .claude/perf-gate.off`
- On: `rm -f .claude/perf-gate.off`

Do it, then tell the user in one line whether the gate is now on or off.
