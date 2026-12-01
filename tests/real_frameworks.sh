#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chokricheikh
# perf-gate - https://github.com/Chokricheikh/perf-gate
#
# Real-framework smoke tests: each builds a tiny project with real benchmarks, makes the code
# ~4x slower, and expects the gate to block; then restores speed and expects it to pass.
#   bash tests/real_frameworks.sh google|pytest|bdn|go ...
# Needs the framework's toolchain; downloads its packages (FetchContent / pip / NuGet / Go modules).
set -u
GATE="$(cd "$(dirname "$0")/.." && pwd)/scripts/perfgate.sh"
pass=0; fail=0
O="$(mktemp -d)"
export PERFGATE_CACHE="$O/cache"
check() { if [ "$2" = "$3" ]; then echo "ok   $1"; pass=$((pass+1)); else echo "FAIL $1 (want $3, got $2)"; fail=$((fail+1)); cat "$O/out" "$O/err" | tail -25 | sed 's/^/     | /'; fi; }
gate()  { echo '{}' | CLAUDE_PROJECT_DIR="$PWD" bash "$GATE" gate >"$O/out" 2>"$O/err"; echo $?; }
newrepo() { local d; d="$(mktemp -d)"; cd "$d" && git init -q && git config core.autocrlf false && git config user.email t@t && git config user.name t; }
scenario() {
  # $1 = name; slow() and fast() edit the code
  git add -A && git commit -qm baseline
  echo '{}' | CLAUDE_PROJECT_DIR="$PWD" bash "$GATE" snapshot
  check "$1: detected" "$(CLAUDE_PROJECT_DIR="$PWD" bash "$GATE" detect | grep -c '^format')" 1
  slow
  local t0=$SECONDS
  check "$1: 4x slower code -> block" "$(gate)" 2
  echo "     ($1 baseline + current + A/B confirm took $((SECONDS - t0))s)"
  grep -q '✗ slower' "$O/err" && echo "     $(grep '✗ slower' "$O/err" | head -2 | tr -s ' ')"
  fast
  check "$1: restored speed -> allow" "$(gate)" 0
}

t_google() {
  newrepo
  cat > CMakeLists.txt <<'EOF'
cmake_minimum_required(VERSION 3.16)
project(gb CXX)
set(CMAKE_CXX_STANDARD 17)
include(FetchContent)
set(BENCHMARK_ENABLE_TESTING OFF CACHE BOOL "" FORCE)
set(BENCHMARK_ENABLE_GTEST_TESTS OFF CACHE BOOL "" FORCE)
FetchContent_Declare(googlebenchmark GIT_REPOSITORY https://github.com/google/benchmark.git GIT_TAG v1.9.1 GIT_SHALLOW TRUE)
FetchContent_MakeAvailable(googlebenchmark)
add_executable(sum_bench bench.cpp)
target_link_libraries(sum_bench benchmark::benchmark_main)
EOF
  cat > bench.cpp <<'EOF'
#include <benchmark/benchmark.h>
#include <vector>
#include "work.h"
static void BM_Sum(benchmark::State& s) {
  std::vector<long long> v(20000, 3);
  for (auto _ : s) benchmark::DoNotOptimize(work(v));
}
BENCHMARK(BM_Sum);
EOF
  fast() { printf '#pragma once\n#include <vector>\ninline long long work(const std::vector<long long>& v) { long long t = 0; for (auto x : v) t += x; return t; }\n' > work.h; }
  slow() { printf '#pragma once\n#include <vector>\n#include <algorithm>\ninline long long work(std::vector<long long> v) { std::sort(v.begin(), v.end(), [](long long a, long long b){ return a > b; }); long long t = 0; for (auto x : v) t += x; return t; }\n' > work.h; }
  fast
  printf 'build-perf/\n' > .gitignore
  scenario "google-benchmark (C++)"
}

t_pytest() {
  newrepo
  mkdir tests
  fast() { printf 'def work(n):\n    return sum(range(n))\n' > lib.py; }
  slow() { printf 'def work(n):\n    t = 0\n    for i in range(n):\n        t += int(str(i))\n    return t\n' > lib.py; }
  fast
  printf 'from lib import work\n\ndef test_work(benchmark):\n    assert benchmark(work, 20000) == sum(range(20000))\n' > tests/test_bench.py
  printf '__pycache__/\n.benchmarks/\n' > .gitignore
  scenario "pytest-benchmark (Python)"
}

t_bdn() {
  newrepo
  mkdir Bench && cd Bench && dotnet new console --force >/dev/null 2>&1 && dotnet add package BenchmarkDotNet -v 0.14.0 >/dev/null 2>&1; cd ..
  cat > Bench/Program.cs <<'EOF'
using BenchmarkDotNet.Attributes;
using BenchmarkDotNet.Running;
public class Sums {
    private readonly int[] data = System.Linq.Enumerable.Range(0, 20000).ToArray();
    [Benchmark] public long Sum() => Work.Run(data);
}
public static class Program { public static void Main(string[] args) => BenchmarkSwitcher.FromAssembly(typeof(Program).Assembly).Run(args); }
EOF
  fast() { printf 'public static class Work { public static long Run(int[] d) { long t = 0; foreach (var x in d) t += x; return t; } }\n' > Bench/Work.cs; }
  slow() { printf 'public static class Work { public static long Run(int[] d) { long t = 0; foreach (var x in d) t += long.Parse(x.ToString()); return t; } }\n' > Bench/Work.cs; }
  fast
  printf 'bin/\nobj/\nBenchmarkDotNet.Artifacts/\n' > .gitignore
  scenario "BenchmarkDotNet (C#)"
}

t_go() {
  newrepo
  printf 'module example.com/sum\n\ngo 1.21\n' > go.mod
  fast() { printf 'package sum\n\nfunc Work(n int) int { t := 0; for i := 0; i < n; i++ { t += i }; return t }\n' > sum.go; }
  slow() { printf 'package sum\n\nimport "strconv"\n\nfunc Work(n int) int { t := 0; for i := 0; i < n; i++ { v, _ := strconv.Atoi(strconv.Itoa(i)); t += v }; return t }\n' > sum.go; }
  fast
  printf 'package sum\n\nimport "testing"\n\nfunc BenchmarkWork(b *testing.B) { for i := 0; i < b.N; i++ { Work(20000) } }\n' > sum_test.go
  scenario "go test -bench (Go)"
}

for t in "$@"; do "t_$t"; done
rm -rf "$O"
echo; echo "$pass passed, $fail failed"; [ "$fail" = 0 ]
