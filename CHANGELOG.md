# Changelog

All notable changes to perf-gate are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- License and author headers in every script.
- Links to the sibling projects in the README.

## [0.1.0] - 2026-11-30

First release.

### Added
- Stop hook that benchmarks Claude's changes against the last commit and blocks on real slowdowns (10% by default).
- The baseline is measured on HEAD in a persistent git worktree outside the repo and cached per commit. Suspected regressions are re-measured A/B to rule out noise.
- Auto-detection for Google Benchmark, criterion, Go, pytest-benchmark, BenchmarkDotNet and vitest, plus a generic `PERFGATE <name> <value>` line format.
- The gate never blocks on broken tooling, and skips docs-only and read-only turns.
- Commands `check`, `init`, `accept`, `profile` and `pause`; agent `perf-reviewer`.
- Unit tests on real output samples, end-to-end scenarios, and real-framework tests in CI.

### Fixed
- `CMakeLists.txt` was ignored as if it were documentation (all `.txt` files were).
- The baseline worktree lived inside the repo, and BenchmarkDotNet found two copies of the project.

[Unreleased]: https://github.com/Chokricheikh/perf-gate/compare/main...HEAD
[0.1.0]: https://github.com/Chokricheikh/perf-gate/commits/main
