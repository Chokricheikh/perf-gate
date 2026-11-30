---
description: Profile a slow benchmark or code path to find exactly where the time goes
argument-hint: "[benchmark name or function]"
allowed-tools: Bash, Read, Grep, Glob, Edit
---

Find out where the time goes in: $ARGUMENTS

1. If a perf-gate check reported a regression, start from the slower benchmark and the current diff (`git diff HEAD`). Often reading the diff is enough: look for allocations or copies inside loops, repeated lookups, a container with worse complexity, exceptions on hot paths, logging, locking, or I/O.
2. If reading is not enough, profile with the right tool for the platform and language (check it is installed first, and tell the user if it is not):
   - **C/C++**: Linux `perf record -g` + `perf report`; macOS `xcrun xctrace record --template 'Time Profiler'`; Windows the Visual Studio profiler, or `vsdiagnostics` from the command line
   - **Rust**: `cargo flamegraph --bench <name>`
   - **Go**: `go test -bench=<name> -cpuprofile cpu.out` then `go tool pprof -top cpu.out`
   - **Python**: `py-spy record -o profile.svg -- python -m pytest -k <name> --benchmark-only`, or `python -m cProfile -s cumtime`
   - **.NET**: `dotnet-trace collect`, or BenchmarkDotNet's `[EventPipeProfiler]` / `[MemoryDiagnoser]`
   - **Node**: `node --cpu-prof`
3. Report the top 3–5 hot spots with file:line and their share of the time, explain why each one is slow, and propose fixes ranked by expected gain and risk.
4. After a fix, run `bash "${CLAUDE_PLUGIN_ROOT}/scripts/perfgate.sh" check` to confirm the gain.
