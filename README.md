<div align="center">

# perf-gate

[![test](https://github.com/Chokricheikh/perf-gate/actions/workflows/test.yml/badge.svg)](https://github.com/Chokricheikh/perf-gate/actions)

**Claude can't make your code slower without you knowing.**

A Claude Code plugin that benchmarks Claude's changes against your last commit and blocks it when it makes your code slower.

Google Benchmark · criterion · Go · pytest-benchmark · BenchmarkDotNet · vitest · anything else

</div>

---

## The problem

Tests tell you the code is **correct**. They don't tell you Claude just turned your O(n) loop into O(n²), copied a vector on every call, or put a database query inside a loop. You find out in production, or never.

## The fix

```
/plugin marketplace add Chokricheikh/perf-gate
/plugin install perf-gate@perf-gate
```

When Claude finishes a task that changed code, perf-gate runs your benchmarks on **your last commit** and on **Claude's version**, and compares them:

```
● Stop hook: perf-gate: you made the code slower. 1 benchmark(s) regressed by more than 10%
  compared with the last commit (attempt 1/3), even after re-measuring to rule out noise:

  benchmark                         before       after    change
  tests/test_bench.py::test_work    432 µs     3.67 ms   +750.1%  ✗ slower

  Find which part of your change causes it and fix it while keeping the behavior.
  Do not touch the benchmarks themselves, shrink their inputs, or add caching that
  only helps the benchmark.

● The new parsing goes through str() for every item. Reverting to integer math…

● perf-gate ✓ no slowdown across 4 benchmark(s); faster: parse_header -18%
```

## Why you can trust the numbers

Benchmark gates usually fail because of **noise**. perf-gate is built around it:

- **A real baseline.** The "before" numbers come from your last commit, built and run in a separate git worktree, on the same machine, with the same command. They are not some number from last week.
- **A/B re-measurement.** A suspected regression is never reported straight away. perf-gate re-runs the baseline, then the new code, and keeps the best run of each side. A single noisy run can't block Claude.
- **A threshold you choose** (10% by default), plus `min_time` to ignore benchmarks too fast to measure reliably.
- **Cached per commit.** The baseline is measured once per commit. The worktree keeps its build cache, so rebuilds are incremental.
- **It never blocks on tooling.** If the build or the benchmark command breaks, perf-gate reports it and lets Claude stop. Correctness is the job of your tests (see [done-gate](https://github.com/Chokricheikh/done-gate) and [cpp-kit](https://github.com/Chokricheikh/cpp-kit)).
- **No cost on other turns.** Questions, read-only turns and docs-only changes never run a benchmark.

## Supported frameworks (auto-detected)

| Language | Framework | Detected when | Command |
|---|---|---|---|
| C++ | Google Benchmark | CMake + `find_package(benchmark)` or FetchContent | builds `build-perf/` in Release, runs every `*bench*` executable |
| Rust | criterion (or nightly `#[bench]`) | `benches/` or `[[bench]]` | `cargo bench` |
| Go | testing | `func Benchmark…` in `_test.go` | `go test -bench=. -count=3` |
| Python | pytest-benchmark | `benchmark(` fixture in tests | `pytest --benchmark-only` |
| C# / .NET | BenchmarkDotNet | a `.csproj` referencing it | `dotnet run -c Release -- --job short` |
| JS / TS | vitest bench | `*.bench.*` files + vitest | `vitest bench --run` |
| Anything | `lines` format | `.perfgate` | your command prints `PERFGATE <name> <value> [ns\|us\|ms\|s]` |

No benchmarks yet? Run **`/perf-gate:init`**: Claude finds your hot paths, asks you which ones matter, and writes the benchmarks.

## Commands

| Command | What it does |
|---|---|
| `/perf-gate:check` | Compare now and show the full table |
| `/perf-gate:init` | Detect, configure, or write benchmarks for your project |
| `/perf-gate:profile` | Find exactly where the time goes (perf, Instruments, VS profiler, pprof, py-spy, dotnet-trace, flamegraph…) |
| `/perf-gate:accept` | Accept a slowdown on purpose, for example the cost of a correctness fix (only for the current code) |
| `/perf-gate:pause off` | Turn the gate off for this project (`on` to re-enable) |

Agent: **`perf-reviewer`** reviews a diff for accidental O(n²), N+1 queries, allocations in hot loops, blocking I/O and lock contention.

## Configuration

Optional `.perfgate` file at your repo root:

```ini
format=google            # google | criterion | go | pytest | bdn | vitest | lines
build=cmake -S . -B build-perf -DCMAKE_BUILD_TYPE=Release && cmake --build build-perf --config Release
bench=./build-perf/parser_bench --benchmark_format=json
threshold=10             # % slowdown that blocks
confirm=1                # extra A/B rounds for suspected regressions
min_time=0               # ignore benchmarks faster than this (ns)
```

`{json}` and `{dir}` in `bench` are replaced by a temp file or folder for formats that write results to disk.

| Env var | Default | |
|---|---|---|
| `PERFGATE_TIMEOUT` | `1800` | Seconds per build or benchmark run |
| `PERFGATE_MAX_ATTEMPTS` | `3` | Blocked stops per prompt before giving up |
| `PERFGATE_DISABLE` | `0` | `1` = off everywhere |
| `PERFGATE_DEBUG` | `0` | `1` = print why the gate did or didn't run |

## FAQ

**My benchmarks take 5 minutes.** Point `bench=` at a fast subset (Google Benchmark `--benchmark_filter`, `go test -bench=Hot`, `pytest -k hot`). The gate is for catching big accidental regressions, not for measuring 1% changes.

**CI machines are noisy, will it flake?** It runs on your machine, where Claude works. Even so, the A/B re-measure exists precisely so that one noisy run doesn't block.

**Requirements?** git, bash and Python 3.8+ (standard library only), plus your benchmark toolchain. It works on Windows, macOS and Linux.

## Also see

- [done-gate](https://github.com/Chokricheikh/done-gate): Claude can't say "done" until your tests, lint and typecheck pass.
- [cpp-kit](https://github.com/Chokricheikh/cpp-kit): the C++ toolkit for Claude Code.
- [token-doctor](https://github.com/Chokricheikh/token-doctor): find out where your Claude Code tokens go, and stop the waste.
- [ai-cpp-kit](https://github.com/Chokricheikh/ai-cpp-kit): put a local LLM in your C++ app (tested llama.cpp engine, Qt/QML chat window, "AI really works" gate).
- [llmtap](https://github.com/Chokricheikh/llmtap): native desktop app that shows, live, every request your AI agents send to the model (prompts, tools, tokens, cost).

## Contributing

PRs welcome, especially for more frameworks (JMH, Catch2 benchmarks, nanobench, hyperfine, Benchmark.js). Tests:

```bash
bash tests/run.sh                                 # unit + end-to-end gate scenarios
bash tests/real_frameworks.sh google pytest bdn go   # real frameworks (downloads packages)
```

## License

MIT
