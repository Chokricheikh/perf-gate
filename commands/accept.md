---
description: Accept the current slowdown on purpose (for example, the cost of a correctness fix)
argument-hint: "[reason]"
allowed-tools: Bash
---

The user accepts the current performance regression. Reason: $ARGUMENTS

Run:

```
bash "${CLAUDE_PLUGIN_ROOT}/scripts/perfgate.sh" accept
```

This only covers the code as it is right now; the gate checks again after the next change. Confirm in one line, and suggest putting the reason in the commit message so the team knows the slowdown was intended.
