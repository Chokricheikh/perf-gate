---
description: Set up perf-gate for this project (finds or writes benchmarks, writes .perfgate)
allowed-tools: Bash, Read, Write, Edit, Grep, Glob
---

Set up perf-gate for this project.

1. Run `bash "${CLAUDE_PLUGIN_ROOT}/scripts/perfgate.sh" detect` to see what is auto-detected.
2. If benchmarks already exist and are detected, run `bash "${CLAUDE_PLUGIN_ROOT}/scripts/perfgate.sh" check` once to confirm it works, and you're done.
3. If benchmarks exist but are not detected, write a `.perfgate` file at the repo root:
   ```ini
   # format: google | criterion | go | pytest | bdn | vitest | lines
   format=google
   # optional, runs before bench in both the baseline and the working tree
   build=cmake -S . -B build-perf -DCMAKE_BUILD_TYPE=Release && cmake --build build-perf --config Release
   # {json} and {dir} are replaced by a temp file / temp folder when the format needs one
   bench=./build-perf/my_bench --benchmark_format=json
   threshold=10
   ```
   With `format=lines`, the bench command just prints lines like `PERFGATE parse_small 1234 ns`, which works with any language or tool.
4. If there are no benchmarks yet, find the project's hot paths (parsing, serialization, core algorithms, request handlers, inner loops) by reading the code, and ask the user which 2–5 matter. Then write small, deterministic benchmarks for them with the project's natural tool:
   - C++: Google Benchmark (CMake `FetchContent` or `find_package(benchmark)`)
   - Rust: criterion
   - Go: `func BenchmarkX(b *testing.B)` in `_test.go` files
   - Python: pytest-benchmark
   - C#: BenchmarkDotNet, in a separate console project
   - JS/TS: vitest bench (`*.bench.ts`)
   Use fixed inputs (no randomness without a seed, no network, no disk I/O unless that is what's measured), and keep the total run time under about a minute.
5. Run `bash "${CLAUDE_PLUGIN_ROOT}/scripts/perfgate.sh" check` and show the result.
6. Remind the user to commit the benchmarks: the baseline is always measured on the last commit.
