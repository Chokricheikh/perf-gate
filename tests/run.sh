#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chokricheikh
# perf-gate - https://github.com/Chokricheikh/perf-gate
#
# perf-gate tests: parser unit tests, then end-to-end gate scenarios in a throwaway git repo.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
GATE="$HERE/../scripts/perfgate.sh"
PY=python3; command -v python3 >/dev/null 2>&1 && python3 -c '' 2>/dev/null || PY=python

echo "== parser unit tests"
"$PY" "$HERE/test_parsers.py" -q 2>&1 | tail -3 || exit 1
"$PY" "$HERE/test_parsers.py" -q >/dev/null 2>&1 || { echo "unit tests failed"; exit 1; }

echo "== end-to-end"
T="$(mktemp -d)"; O="$(mktemp -d)"
trap 'git -C "$T" worktree prune >/dev/null 2>&1; rm -rf "$T" "$O"' EXIT
export PG_LOG="$O/runs.log" PG_FLAKE="$O/flake" PERFGATE_CACHE="$O/cache"
pass=0; fail=0
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; pass=$((pass+1)); else echo "FAIL $1 (want $3, got $2)"; fail=$((fail+1)); sed 's/^/     | /' "$O/err" "$O/out" 2>/dev/null | tail -12; fi; }
has()   { if grep -q -- "$2" "$O/$3"; then echo "ok   $1"; pass=$((pass+1)); else echo "FAIL $1 (no '$2' in $3)"; fail=$((fail+1)); sed 's/^/     | /' "$O/$3" | tail -8; fi; }
gate()  { echo '{}' | CLAUDE_PROJECT_DIR="$T" bash "$GATE" gate >"$O/out" 2>"$O/err"; echo $?; }
snap()  { echo '{}' | CLAUDE_PROJECT_DIR="$T" bash "$GATE" snapshot; }
speed() { printf '%s\n' "$1" > "$T/speed.txt"; }
runs_in_worktree() { grep -c '/worktree$' "$PG_LOG" 2>/dev/null || echo 0; }

cd "$T" && git init -q && git config core.autocrlf false && git config user.email t@t && git config user.name t
# A deterministic "benchmark": reports the number in speed.txt, unless a one-shot flake is armed.
cat > bench.sh <<'EOF'
echo "$PWD" >> "$PG_LOG"
if [ -f "$PG_FLAKE" ]; then rm -f "$PG_FLAKE"; echo "PERFGATE parse 900 us"; else echo "PERFGATE parse $(cat speed.txt) us"; fi
echo "PERFGATE stable 50 us"
EOF
printf 'format=lines\nbench=bash bench.sh\nthreshold=10\n' > .perfgate
speed 100
git add -A && git commit -qm init

check "detect reads .perfgate" "$(CLAUDE_PROJECT_DIR="$T" bash "$GATE" detect | grep -c 'format   : lines')" 1

snap
check "no change -> allow, nothing measured" "$(gate)" 0
check "no change -> no benchmark run" "$(cat "$PG_LOG" 2>/dev/null | wc -l | tr -d ' ')" 0

echo "# docs" > README.md
check "docs-only change -> allow, nothing measured" "$(gate)" 0
check "docs-only change -> no benchmark run" "$(cat "$PG_LOG" 2>/dev/null | wc -l | tr -d ' ')" 0

speed 150
check "50% slower -> block (exit 2)" "$(gate)" 2
has "report names the slow benchmark" "parse" err
has "report shows +50.0%" "+50.0%" err
has "report tells Claude not to game benchmarks" "Do not touch the benchmarks" err
check "stable benchmark is not reported" "$(grep -c 'stable' "$O/err")" 0
check "baseline measured in a separate worktree" "$([ "$(runs_in_worktree)" -ge 1 ] && echo yes)" yes

CLAUDE_PROJECT_DIR="$T" bash "$GATE" accept >/dev/null
check "accepted slowdown -> allow" "$(gate)" 0

speed 160
check "new change after accept -> checked again (block)" "$(gate)" 2

wt_before="$(runs_in_worktree)"
speed 105
check "5% slower (under threshold) -> allow" "$(gate)" 0
has "success message" "no slowdown" out
check "baseline cached per commit (worktree not re-run without suspects)" "$(runs_in_worktree)" "$wt_before"

speed 50
check "2x faster -> allow" "$(gate)" 0
has "success message mentions faster" "faster: parse" out

speed 101; touch "$PG_FLAKE"
check "one noisy run -> re-measured A/B, allow" "$(gate)" 0
has "noise re-measure was announced" "re-measuring" err

snap; speed 200
for i in 1 2 3; do gate >/dev/null; done
check "after 3 blocked attempts -> let go" "$(gate)" 0
has "give-up message" "after 3 attempts" out

snap; speed 300; mkdir -p .claude && touch .claude/perf-gate.off
check "paused -> allow" "$(gate)" 0
rm -rf .claude

snap; printf 'format=lines\nbench=bash does-not-exist.sh\n' > .perfgate; speed 120
check "broken bench command -> allow (never blocks on tooling)" "$(gate)" 0
has "reports it could not measure" "could not measure" out
git checkout -q .perfgate

rm .perfgate; git commit -qam "no config"; snap; speed 999
check "no benchmarks in project -> allow" "$(gate)" 0

N="$(mktemp -d)"
check "not a git repo -> allow" "$(echo '{}' | CLAUDE_PROJECT_DIR="$N" bash "$GATE" gate >/dev/null 2>&1; echo $?)" 0
rm -rf "$N"

echo; echo "$pass passed, $fail failed"; [ "$fail" = 0 ]
