#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chokricheikh
# perf-gate - https://github.com/Chokricheikh/perf-gate

"""perf-gate: Claude can't make your code slower without you knowing.

Commands:
  detect     show the benchmark setup perf-gate found
  check      compare benchmarks of the working tree against HEAD and print a table
  accept     accept the current slowdown (until the code changes again)
  snapshot   (UserPromptSubmit hook) remember the state of the work tree
  gate       (Stop hook) if code changed, compare; exit 2 with a report on regression

How it works: the baseline is measured on the committed code (HEAD) in a separate
git worktree, cached per commit, then compared with the working tree. Suspected
regressions are re-measured A/B (baseline, then current) and the best run of each
side is kept, so random noise does not block Claude.

Config: an optional .perfgate file (key=value) at the repo root:
  format=google|criterion|go|pytest|bdn|vitest|lines   (auto-detected if absent)
  bench=<command that runs the benchmarks>
  build=<command run before bench, in both trees>
  threshold=10       percent slowdown that blocks
  confirm=1          extra A/B rounds for suspected regressions
  min_time=0         ignore benchmarks faster than this many nanoseconds
Environment: PERFGATE_DISABLE=1, PERFGATE_TIMEOUT=1800, PERFGATE_MAX_ATTEMPTS=3
"""
import glob
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile

UNITS = {"ns": 1.0, "us": 1e3, "µs": 1e3, "μs": 1e3, "ms": 1e6, "s": 1e9}
# Changes to these alone never trigger a measurement. (Not .txt: CMakeLists.txt is code.)
DOC_RE = re.compile(r"(\.(md|markdown|rst|adoc)$|^docs?/|^LICENSE|^CHANGELOG|^\.github/|^\.perfgate$)", re.I)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def bash():
    return shutil.which("bash") or "bash"


def run(cmd, cwd, timeout=None, capture=True):
    """Run a shell command with bash (also on Windows, where hooks run in Git Bash)."""
    env = dict(os.environ, CI="true")
    return subprocess.run([bash(), "-c", cmd], cwd=cwd, timeout=timeout, env=env,
                          stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.STDOUT if capture else None,
                          stdin=subprocess.DEVNULL, universal_newlines=True,
                          encoding="utf-8", errors="replace")


def git(*args, cwd=None):
    p = subprocess.run(["git"] + list(args), cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       universal_newlines=True, encoding="utf-8", errors="replace")
    return p.stdout.strip() if p.returncode == 0 else None


def fmt_ns(ns):
    for unit, div in (("s", 1e9), ("ms", 1e6), ("µs", 1e3)):
        if ns >= div:
            return "%.3g %s" % (ns / div, unit)
    return "%.3g ns" % ns


def to_ns(value, unit):
    return float(value) * UNITS.get((unit or "ns").strip(), 1.0)


# ---------------------------------------------------------------------------
# Parsers: each returns {benchmark name: [samples in ns, lower is better]}
# ---------------------------------------------------------------------------

def _add(out, name, ns):
    out.setdefault(name, []).append(float(ns))


def parse_google(text):
    """Google Benchmark --benchmark_format=json (possibly several JSON documents)."""
    out = {}
    for doc in _json_documents(text):
        rows = doc.get("benchmarks", [])
        medians = [b for b in rows if b.get("aggregate_name") == "median"]
        for b in (medians or [b for b in rows if b.get("run_type", "iteration") == "iteration"]):
            if b.get("error_occurred"):
                continue
            name = b.get("run_name") or b.get("name")
            _add(out, name, to_ns(b["real_time"], b.get("time_unit", "ns")))
    return out


def parse_go(text):
    """go test -bench output: 'BenchmarkFoo-8   1000   1234 ns/op'."""
    out = {}
    pkg = ""
    for line in text.splitlines():
        m = re.match(r"^pkg:\s*(\S+)", line)
        if m:
            pkg = m.group(1)
            continue
        m = re.match(r"^(Benchmark\S+?)(?:-\d+)?\s+\d+\s+([\d.]+)\s+ns/op", line)
        if m:
            _add(out, (pkg + "." if pkg else "") + m.group(1), float(m.group(2)))
    return out


def parse_pytest(text):
    """pytest-benchmark --benchmark-json file content."""
    out = {}
    doc = json.loads(text)
    for b in doc.get("benchmarks", []):
        _add(out, b.get("fullname") or b["name"], b["stats"]["median"] * 1e9)
    return out


def parse_bdn(text):
    """BenchmarkDotNet JSON report (results/*-report*.json)."""
    out = {}
    doc = json.loads(text)
    for b in doc.get("Benchmarks", []):
        stats = b.get("Statistics") or {}
        if "Median" not in stats:
            continue
        name = b.get("FullName") or "%s.%s%s" % (b.get("Type", ""), b.get("Method", ""), b.get("Parameters", ""))
        _add(out, name, stats["Median"])
    return out


def parse_vitest(text):
    """vitest bench --outputJson file content (times in ms)."""
    out = {}
    doc = json.loads(text)
    for f in doc.get("files", []):
        for g in f.get("groups", []):
            for b in g.get("benchmarks", []):
                v = b.get("median", b.get("mean"))
                if v is not None:
                    _add(out, "%s > %s" % (g.get("fullName", ""), b["name"]), v * 1e6)
    return out


def parse_criterion_dir(target_dir):
    """Criterion writes target/criterion/<bench>/new/estimates.json after each run."""
    out = {}
    base = os.path.join(target_dir, "criterion")
    for est in glob.glob(os.path.join(base, "**", "new", "estimates.json"), recursive=True):
        rel = os.path.relpath(os.path.dirname(os.path.dirname(est)), base).replace(os.sep, "/")
        if rel.startswith("report"):
            continue
        with open(est, encoding="utf-8") as fh:
            doc = json.load(fh)
        _add(out, rel, (doc.get("median") or doc["mean"])["point_estimate"])
    return out


def parse_rust_libtest(text):
    """Nightly #[bench]: 'test foo ... bench:   1,234 ns/iter (+/- 5)'."""
    out = {}
    for m in re.finditer(r"^test (\S+)\s+\.\.\. bench:\s+([\d,.]+) ns/iter", text, re.M):
        _add(out, m.group(1), float(m.group(2).replace(",", "")))
    return out


def parse_lines(text):
    """Generic: any line 'PERFGATE <name> <value> [ns|us|ms|s]' (lower is better)."""
    out = {}
    for m in re.finditer(r"^PERFGATE\s+(\S+)\s+([0-9.eE+-]+)\s*(ns|us|µs|ms|s)?\s*$", text, re.M):
        _add(out, m.group(1), to_ns(m.group(2), m.group(3)))
    return out


def _json_documents(text):
    dec = json.JSONDecoder()
    i, docs = 0, []
    while True:
        j = text.find("{", i)
        if j < 0:
            return docs
        try:
            doc, end = dec.raw_decode(text, j)
            if isinstance(doc, dict):
                docs.append(doc)
            i = end
        except ValueError:
            i = j + 1


# ---------------------------------------------------------------------------
# Config and detection
# ---------------------------------------------------------------------------

def read_config(root):
    cfg = {}
    path = os.path.join(root, ".perfgate")
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    cfg[k.strip()] = v.strip()
    return cfg


def _grep(pattern, files):
    rx = re.compile(pattern)
    for f in files:
        try:
            with open(f, encoding="utf-8", errors="ignore") as fh:
                if rx.search(fh.read()):
                    return f
        except OSError:
            pass
    return None


def _tracked(root, pattern):
    out = git("ls-files", pattern, cwd=root) or ""
    return [os.path.join(root, f) for f in out.splitlines() if f]


def detect(root):
    """Return a setup dict {format, bench, build?, ...} or None."""
    cfg = read_config(root)
    if "bench" in cfg or "format" in cfg:
        if "format" not in cfg:
            cfg["format"] = "lines"
        return cfg
    setup = None
    if os.path.isfile(os.path.join(root, "Cargo.toml")) and (
            os.path.isdir(os.path.join(root, "benches")) or _grep(r"\[\[bench\]\]", [os.path.join(root, "Cargo.toml")])):
        setup = {"format": "criterion", "bench": "cargo bench"}
    elif os.path.isfile(os.path.join(root, "go.mod")) and _grep(r"func Benchmark", _tracked(root, "*_test.go")):
        setup = {"format": "go", "bench": "go test -run='^$' -bench=. -count=3 ./..."}
    elif _grep(r"\bbenchmark\(|@pytest\.mark\.benchmark", _tracked(root, "*test*.py")):
        setup = {"format": "pytest", "bench": "python -m pytest -q --benchmark-only --benchmark-json={json}"}
    elif _grep(r"BenchmarkDotNet", _tracked(root, "*.csproj")):
        proj = _grep(r"BenchmarkDotNet", _tracked(root, "*.csproj"))
        rel = os.path.relpath(proj, root).replace(os.sep, "/")
        setup = {"format": "bdn",
                 "bench": 'dotnet run -c Release --project "%s" -- --filter "*" --job short --exporters json --artifacts {dir}' % rel}
    elif os.path.isfile(os.path.join(root, "package.json")) and _tracked(root, "*.bench.*") and _grep(
            r'"vitest"', [os.path.join(root, "package.json")]):
        setup = {"format": "vitest", "bench": "npx vitest bench --run --outputJson {json}"}
    elif os.path.isfile(os.path.join(root, "CMakeLists.txt")) and _grep(
            r"find_package\(\s*benchmark|google/benchmark", _tracked(root, "*CMakeLists.txt")):
        setup = {"format": "google",
                 "build": "cmake -S . -B build-perf -DCMAKE_BUILD_TYPE=Release -DBENCHMARK_ENABLE_TESTING=OFF >/dev/null && "
                          "cmake --build build-perf --config Release --parallel",
                 "bench": "{google_auto}"}
    if setup:
        setup.update({k: v for k, v in cfg.items() if k not in ("bench", "format")})
    return setup


# ---------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------

class BenchError(Exception):
    pass


def _google_auto_cmd(tree):
    exes = []
    for p in glob.glob(os.path.join(tree, "build-perf", "**", "*bench*"), recursive=True):
        rel = os.path.relpath(p, tree).replace(os.sep, "/")
        if not os.path.isfile(p) or re.search(r"(^|/)(_deps|CMakeFiles)/|\.dir/|\.tlog/", rel):
            continue
        base = os.path.basename(p)
        if os.name == "nt":
            ok = base.lower().endswith(".exe")
        else:
            ok = os.access(p, os.X_OK) and ("." not in base or base.rsplit(".", 1)[1] in ("out", "bin", "run"))
        if ok:
            exes.append(rel)
    if not exes:
        raise BenchError("no executable named *bench* found in build-perf/ after the build")
    return " && ".join('"./%s" --benchmark_format=json --benchmark_repetitions=3 --benchmark_report_aggregates_only=true'
                       % e for e in sorted(exes))


def measure(setup, tree, timeout):
    """Build (if configured) and run the benchmarks in `tree`. Returns {name: ns}."""
    if setup.get("build"):
        p = run(setup["build"], tree, timeout)
        if p.returncode != 0:
            raise BenchError("build failed in %s:\n%s" % (tree, _tail(p.stdout)))
    tmp = tempfile.mkdtemp(prefix="perfgate")
    try:
        json_path = os.path.join(tmp, "out.json")
        cmd = setup["bench"]
        if "{google_auto}" in cmd:
            cmd = cmd.replace("{google_auto}", _google_auto_cmd(tree))
        cmd = cmd.replace("{json}", '"%s"' % json_path.replace("\\", "/")).replace("{dir}", '"%s"' % tmp.replace("\\", "/"))
        p = run(cmd, tree, timeout)
        if p.returncode != 0:
            raise BenchError("benchmark command failed (exit %d): %s\n%s" % (p.returncode, cmd, _tail(p.stdout)))
        fmt = setup.get("format", "lines")
        if fmt == "google":
            res = parse_google(p.stdout)
        elif fmt == "go":
            res = parse_go(p.stdout)
        elif fmt == "pytest":
            res = parse_pytest(_read(json_path))
        elif fmt == "vitest":
            res = parse_vitest(_read(json_path))
        elif fmt == "bdn":
            res = {}
            for f in glob.glob(os.path.join(tmp, "results", "*-report*.json")):
                for k, v in parse_bdn(_read(f)).items():
                    res.setdefault(k, []).extend(v)
        elif fmt == "criterion":
            res = parse_criterion_dir(os.path.join(tree, "target")) or parse_rust_libtest(p.stdout)
        else:
            res = parse_lines(p.stdout)
        if not res:
            raise BenchError("the benchmark command ran but no results were found (format=%s)\n%s" % (fmt, _tail(p.stdout)))
        return {k: statistics.median(v) for k, v in res.items()}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _read(path):
    if not os.path.isfile(path):
        raise BenchError("expected benchmark output file was not written: %s" % path)
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _tail(text, n=25):
    return "\n".join((text or "").splitlines()[-n:])


# ---------------------------------------------------------------------------
# State: fingerprint, baseline worktree, cache
# ---------------------------------------------------------------------------

def state_dir(root):
    d = os.path.join(git("rev-parse", "--absolute-git-dir", cwd=root), "perf-gate")
    os.makedirs(d, exist_ok=True)
    return d


def fingerprint(root):
    h = hashlib.sha1()
    h.update((git("diff", "HEAD", cwd=root) or git("diff", cwd=root) or "").encode("utf-8", "replace"))
    for f in (git("ls-files", "--others", "--exclude-standard", cwd=root) or "").splitlines()[:2000]:
        h.update(f.encode())
        try:
            with open(os.path.join(root, f), "rb") as fh:
                h.update(hashlib.sha1(fh.read()).digest())
        except OSError:
            pass
    return h.hexdigest()


def changed_code_files(root):
    names = set((git("diff", "HEAD", "--name-only", cwd=root) or "").splitlines())
    names |= set((git("ls-files", "--others", "--exclude-standard", cwd=root) or "").splitlines())
    return [n for n in names if n and not DOC_RE.search(n)]


def worktree_path(root):
    """Outside the repo: tools like BenchmarkDotNet scan subfolders and choke on a second copy."""
    base = os.environ.get("PERFGATE_CACHE") or os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") \
        or os.path.join(os.path.expanduser("~"), ".cache")
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=root) or root
    key = hashlib.sha1(os.path.normcase(os.path.abspath(common)).encode()).hexdigest()[:12]
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", os.path.basename(root))[:40]
    return os.path.join(base, "perf-gate", "%s-%s" % (name, key), "worktree")


def baseline_tree(root, sha):
    """A persistent worktree checked out at `sha`; keeps build caches between runs."""
    wt = worktree_path(root)
    os.makedirs(os.path.dirname(wt), exist_ok=True)
    if os.path.isdir(os.path.join(wt, ".git")) or os.path.isfile(os.path.join(wt, ".git")):
        if git("-C", wt, "checkout", "-q", "--force", "--detach", sha) is None:
            shutil.rmtree(wt, ignore_errors=True)
            git("worktree", "prune", cwd=root)
    if not os.path.exists(wt):
        if git("worktree", "add", "-q", "--detach", "--force", wt, sha, cwd=root) is None:
            raise BenchError("could not create a git worktree for the baseline at %s" % sha[:8])
    # Benchmarks and config in the working tree define what is measured on both sides.
    src_cfg = os.path.join(root, ".perfgate")
    if os.path.isfile(src_cfg):
        shutil.copyfile(src_cfg, os.path.join(wt, ".perfgate"))
    return wt


def cached_baseline(root, setup, timeout):
    sha = git("rev-parse", "HEAD", cwd=root)
    if not sha:
        return None, None
    key = hashlib.sha1(json.dumps(setup, sort_keys=True).encode()).hexdigest()[:12]
    cache = os.path.join(state_dir(root), "baseline-%s-%s.json" % (sha[:12], key))
    if os.path.isfile(cache):
        with open(cache, encoding="utf-8") as fh:
            return json.load(fh), sha
    wt = baseline_tree(root, sha)
    base = measure(setup, wt, timeout)
    with open(cache, "w", encoding="utf-8") as fh:
        json.dump(base, fh)
    return base, sha


# ---------------------------------------------------------------------------
# Comparing
# ---------------------------------------------------------------------------

def compare(base, cur, threshold, min_time=0.0):
    rows = []
    for name in sorted(set(base) | set(cur)):
        b, c = base.get(name), cur.get(name)
        if b is None or c is None:
            rows.append({"name": name, "before": b, "after": c, "change": None, "status": "new" if b is None else "gone"})
            continue
        if max(b, c) < min_time or b <= 0:
            rows.append({"name": name, "before": b, "after": c, "change": 0.0, "status": "tiny"})
            continue
        change = (c - b) / b * 100.0
        status = "slower" if change > threshold else ("faster" if change < -threshold else "same")
        rows.append({"name": name, "before": b, "after": c, "change": change, "status": status})
    return rows


def table(rows, only=None):
    shown = [r for r in rows if only is None or r["status"] in only]
    if not shown:
        return ""
    w = max(9, max(len(r["name"]) for r in shown))
    lines = ["  %-*s  %10s  %10s  %8s" % (w, "benchmark", "before", "after", "change")]
    mark = {"slower": "✗ slower", "faster": "✓ faster", "same": "", "new": "new", "gone": "removed", "tiny": ""}
    for r in shown:
        lines.append("  %-*s  %10s  %10s  %8s  %s" % (
            w, r["name"], fmt_ns(r["before"]) if r["before"] is not None else "-",
            fmt_ns(r["after"]) if r["after"] is not None else "-",
            ("%+.1f%%" % r["change"]) if r["change"] is not None else "", mark[r["status"]]))
    return "\n".join(lines)


def evaluate(root, setup, timeout, log=lambda *_: None):
    """Measure, compare, and re-measure suspects A/B. Returns (rows, sha)."""
    threshold = float(setup.get("threshold", 10))
    min_time = float(setup.get("min_time", 0))
    base, sha = cached_baseline(root, setup, timeout)
    if base is None:
        return None, None
    cur = measure(setup, root, timeout)
    rows = compare(base, cur, threshold, min_time)
    rounds = int(setup.get("confirm", 1))
    for _ in range(rounds):
        suspects = [r["name"] for r in rows if r["status"] == "slower"]
        if not suspects:
            break
        log("perf-gate: %d suspected regression(s), re-measuring A/B to rule out noise…" % len(suspects))
        wt = baseline_tree(root, sha)
        b2 = measure(setup, wt, timeout)
        c2 = measure(setup, root, timeout)
        base = {k: min(v, b2.get(k, v)) for k, v in base.items()}
        cur = {k: min(v, c2.get(k, v)) for k, v in cur.items()}
        rows = compare(base, cur, threshold, min_time)
    return rows, sha


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def debug(msg):
    if os.environ.get("PERFGATE_DEBUG") == "1":
        print("perf-gate[debug]: " + msg, file=sys.stderr)


def system_message(msg):
    print(json.dumps({"systemMessage": msg}, ensure_ascii=False))


def cmd_detect(root):
    s = detect(root)
    if not s:
        print("perf-gate: no benchmarks found. Run /perf-gate:init to set them up.")
        return 0
    for k in ("format", "build", "bench", "threshold", "confirm", "min_time"):
        if k in s:
            print("%-9s: %s" % (k, s[k]))
    return 0


def cmd_check(root):
    setup = detect(root)
    if not setup:
        print("perf-gate: no benchmarks found. Run /perf-gate:init to set them up.")
        return 0
    timeout = int(os.environ.get("PERFGATE_TIMEOUT", "1800"))
    try:
        rows, sha = evaluate(root, setup, timeout, log=print)
    except (BenchError, subprocess.TimeoutExpired) as e:
        print("perf-gate: %s" % e)
        return 1
    if rows is None:
        print("perf-gate: no commit to compare against yet.")
        return 0
    print("Compared with HEAD %s (threshold %s%%):" % (sha[:8], setup.get("threshold", 10)))
    print(table(rows))
    return 1 if any(r["status"] == "slower" for r in rows) else 0


def cmd_gate(root):
    sys.stdin.read() if not sys.stdin.isatty() else None
    if os.environ.get("PERFGATE_DISABLE") == "1" or os.path.isfile(os.path.join(root, ".claude", "perf-gate.off")):
        debug("disabled")
        return 0
    if git("rev-parse", "--is-inside-work-tree", cwd=root) != "true":
        debug("not a git repository: %s" % root)
        return 0
    setup = detect(root)
    if not setup:
        debug("no benchmarks detected")
        return 0
    sd = state_dir(root)
    now = fingerprint(root)
    base_file = os.path.join(sd, "snapshot")
    if os.path.isfile(base_file) and open(base_file).read().strip() == now:
        debug("nothing changed since the prompt")
        return 0
    if not changed_code_files(root):
        debug("only docs changed")
        return 0
    if os.path.isfile(os.path.join(sd, "accepted")) and now in open(os.path.join(sd, "accepted")).read().split():
        debug("slowdown accepted for this exact state")
        return 0

    max_attempts = int(os.environ.get("PERFGATE_MAX_ATTEMPTS", "3"))
    att_file = os.path.join(sd, "attempts")
    try:
        attempts = int(open(att_file).read().strip())
    except (OSError, ValueError):
        attempts = 0
    if attempts >= max_attempts:
        system_message("perf-gate: still slower after %d attempts, letting Claude stop. Run /perf-gate:check to see the numbers, "
                       "or /perf-gate:accept if the slowdown is intended." % max_attempts)
        return 0

    timeout = int(os.environ.get("PERFGATE_TIMEOUT", "1800"))
    try:
        rows, _sha = evaluate(root, setup, timeout, log=lambda m: print(m, file=sys.stderr))
    except subprocess.TimeoutExpired:
        system_message("perf-gate: benchmarks timed out after %ds; skipped." % timeout)
        return 0
    except BenchError as e:
        # A broken build or bench run is reported, not blocked on: done-gate / cpp-kit own correctness.
        system_message("perf-gate: could not measure (%s). Skipped." % str(e).splitlines()[0])
        return 0
    if rows is None:
        return 0

    slower = [r for r in rows if r["status"] == "slower"]
    faster = [r for r in rows if r["status"] == "faster"]
    if not slower:
        with open(att_file, "w") as fh:
            fh.write("0")
        with open(base_file, "w") as fh:
            fh.write(now)
        msg = "perf-gate ✓ no slowdown across %d benchmark(s)" % len([r for r in rows if r["change"] is not None])
        if faster:
            msg += "; faster: " + ", ".join("%s %+.0f%%" % (r["name"], r["change"]) for r in faster[:3])
        system_message(msg)
        return 0

    with open(att_file, "w") as fh:
        fh.write(str(attempts + 1))
    threshold = setup.get("threshold", 10)
    print("perf-gate: you made the code slower. %d benchmark(s) regressed by more than %s%% compared with the last commit "
          "(attempt %d/%d), even after re-measuring to rule out noise:\n" % (len(slower), threshold, attempts + 1, max_attempts),
          file=sys.stderr)
    print(table(rows, only=("slower",)) + "\n", file=sys.stderr)
    print("Find which part of your change causes it (diff the hot path, look for extra allocations, copies, lookups, "
          "I/O or a worse algorithm) and fix it while keeping the behavior.\n"
          "Do not touch the benchmarks themselves, shrink their inputs, or add caching that only helps the benchmark.\n"
          "If the slowdown is the price of a correctness fix or was requested, stop and explain it to the user; "
          "they can accept it with /perf-gate:accept.", file=sys.stderr)
    return 2


def cmd_snapshot(root):
    sys.stdin.read() if not sys.stdin.isatty() else None
    if git("rev-parse", "--is-inside-work-tree", cwd=root) != "true":
        return 0
    sd = state_dir(root)
    with open(os.path.join(sd, "snapshot"), "w") as fh:
        fh.write(fingerprint(root))
    with open(os.path.join(sd, "attempts"), "w") as fh:
        fh.write("0")
    return 0


def cmd_accept(root):
    sd = state_dir(root)
    fp = fingerprint(root)
    with open(os.path.join(sd, "accepted"), "a") as fh:
        fh.write(fp + "\n")
    print("perf-gate: current slowdown accepted. The gate will check again after the next code change.")
    return 0


def native_path(p):
    """Git Bash may hand us /c/... or /tmp/... paths; native Windows Python needs C:\\..."""
    if os.name == "nt" and p.startswith("/") and shutil.which("cygpath"):
        out = subprocess.run(["cygpath", "-w", p], stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()
        return out or p
    return p


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "check"
    root = native_path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    top = git("rev-parse", "--show-toplevel", cwd=root)
    if top:
        root = top
    handlers = {"detect": cmd_detect, "check": cmd_check, "gate": cmd_gate,
                "snapshot": cmd_snapshot, "accept": cmd_accept}
    if cmd not in handlers:
        print(__doc__)
        return 0
    return handlers[cmd](root)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except AttributeError:
        pass
    sys.exit(main(sys.argv))
