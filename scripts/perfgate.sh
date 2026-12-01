#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chokricheikh
# perf-gate - https://github.com/Chokricheikh/perf-gate
#
# Find a Python 3.8+ and run perfgate.py with it. If there is none, do nothing (never block Claude).
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for py in python3 python; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
    exec "$py" "$here/perfgate.py" "$@"
  fi
done
if command -v py >/dev/null 2>&1 && py -3 -c '' >/dev/null 2>&1; then
  exec py -3 "$here/perfgate.py" "$@"
fi
[ "${1:-}" = "gate" ] || [ "${1:-}" = "snapshot" ] && { cat >/dev/null 2>&1; exit 0; }
echo "perf-gate needs Python 3.8 or newer." >&2
exit 1
