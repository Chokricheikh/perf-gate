# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chokricheikh
# perf-gate - https://github.com/Chokricheikh/perf-gate

"""Unit tests for perf-gate's parsers and comparison, on real-world output samples."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import perfgate as pg  # noqa: E402

GOOGLE_ITER = """
2026-11-30T10:00:00+00:00
Running ./bench
{
  "context": {"date": "2026-11-30", "num_cpus": 8, "library_build_type": "release"},
  "benchmarks": [
    {"name": "BM_Parse/64", "run_name": "BM_Parse/64", "run_type": "iteration", "iterations": 100000,
     "real_time": 1.5, "cpu_time": 1.49, "time_unit": "us"},
    {"name": "BM_Sort", "run_name": "BM_Sort", "run_type": "iteration", "iterations": 1000,
     "real_time": 2.5, "cpu_time": 2.4, "time_unit": "ms"}
  ]
}
"""

GOOGLE_AGG = json.dumps({"benchmarks": [
    {"name": "BM_Hash_mean", "run_name": "BM_Hash", "run_type": "aggregate", "aggregate_name": "mean",
     "real_time": 120.0, "time_unit": "ns"},
    {"name": "BM_Hash_median", "run_name": "BM_Hash", "run_type": "aggregate", "aggregate_name": "median",
     "real_time": 110.0, "time_unit": "ns"},
    {"name": "BM_Hash_stddev", "run_name": "BM_Hash", "run_type": "aggregate", "aggregate_name": "stddev",
     "real_time": 5.0, "time_unit": "ns"},
]})

GO_OUT = """goos: linux
goarch: amd64
pkg: example.com/lib/parse
cpu: Intel(R) Xeon(R)
BenchmarkParse-8     	  500000	      2400 ns/op	     512 B/op	       3 allocs/op
BenchmarkParse-8     	  500000	      2600 ns/op	     512 B/op	       3 allocs/op
BenchmarkParse-8     	  500000	      2500 ns/op	     512 B/op	       3 allocs/op
BenchmarkTiny-8      	1000000000	         0.2512 ns/op
PASS
ok  	example.com/lib/parse	4.213s
"""

PYTEST_JSON = json.dumps({"machine_info": {}, "benchmarks": [
    {"group": None, "name": "test_parse", "fullname": "tests/test_bench.py::test_parse",
     "stats": {"min": 0.0001, "max": 0.0003, "mean": 0.00015, "median": 0.00012, "rounds": 1000}},
]})

BDN_JSON = json.dumps({"Title": "Bench-20261130", "Benchmarks": [
    {"DisplayInfo": "Parser.Parse: DefaultJob", "Type": "Parser", "Method": "Parse", "Parameters": "",
     "FullName": "Bench.Parser.Parse", "Statistics": {"Mean": 1550.2, "Median": 1500.5, "StandardError": 3.1}},
    {"Type": "Parser", "Method": "Broken", "FullName": "Bench.Parser.Broken", "Statistics": None},
]})

VITEST_JSON = json.dumps({"files": [{"filepath": "/app/sum.bench.ts", "groups": [
    {"fullName": "sum.bench.ts > sum", "benchmarks": [
        {"id": "1", "name": "loop", "rank": 1, "hz": 500000, "mean": 0.002, "median": 0.0019},
        {"id": "2", "name": "reduce", "rank": 2, "hz": 250000, "mean": 0.004},
    ]}]}]})

RUST_LIBTEST = """running 2 tests
test bench_parse ... bench:       1,234 ns/iter (+/- 56)
test bench_small ... bench:          12 ns/iter (+/- 1)

test result: ok. 0 passed; 0 failed; 0 ignored; 2 measured
"""


class Parsers(unittest.TestCase):
    def test_google_iterations(self):
        r = pg.parse_google(GOOGLE_ITER)
        self.assertAlmostEqual(r["BM_Parse/64"][0], 1500.0)
        self.assertAlmostEqual(r["BM_Sort"][0], 2.5e6)

    def test_google_prefers_median_aggregate(self):
        self.assertEqual(pg.parse_google(GOOGLE_AGG), {"BM_Hash": [110.0]})

    def test_google_several_documents(self):
        r = pg.parse_google(GOOGLE_ITER + "\n" + GOOGLE_AGG)
        self.assertEqual(set(r), {"BM_Parse/64", "BM_Sort", "BM_Hash"})

    def test_go(self):
        r = pg.parse_go(GO_OUT)
        self.assertEqual(r["example.com/lib/parse.BenchmarkParse"], [2400.0, 2600.0, 2500.0])
        self.assertAlmostEqual(r["example.com/lib/parse.BenchmarkTiny"][0], 0.2512)

    def test_pytest(self):
        r = pg.parse_pytest(PYTEST_JSON)
        self.assertAlmostEqual(r["tests/test_bench.py::test_parse"][0], 120000.0)

    def test_bdn_skips_failed(self):
        self.assertEqual(pg.parse_bdn(BDN_JSON), {"Bench.Parser.Parse": [1500.5]})

    def test_vitest_median_then_mean(self):
        r = pg.parse_vitest(VITEST_JSON)
        self.assertAlmostEqual(r["sum.bench.ts > sum > loop"][0], 1900.0)
        self.assertAlmostEqual(r["sum.bench.ts > sum > reduce"][0], 4000.0)

    def test_rust_libtest(self):
        self.assertEqual(pg.parse_rust_libtest(RUST_LIBTEST), {"bench_parse": [1234.0], "bench_small": [12.0]})

    def test_criterion_dir(self):
        d = tempfile.mkdtemp()
        for name, med in (("parse", 1000.0), ("group/fast", 50.0)):
            p = os.path.join(d, "criterion", *name.split("/"), "new")
            os.makedirs(p)
            with open(os.path.join(p, "estimates.json"), "w") as fh:
                json.dump({"mean": {"point_estimate": med * 1.1}, "median": {"point_estimate": med}}, fh)
        os.makedirs(os.path.join(d, "criterion", "report"))
        self.assertEqual(pg.parse_criterion_dir(d), {"parse": [1000.0], "group/fast": [50.0]})

    def test_lines_units(self):
        r = pg.parse_lines("noise\nPERFGATE a 5 us\nPERFGATE b 2ms\nPERFGATE c 1.5e3\nPERFGATE d 3 s\n")
        self.assertEqual(r, {"a": [5000.0], "b": [2e6], "c": [1500.0], "d": [3e9]})


class Compare(unittest.TestCase):
    def test_statuses(self):
        rows = {r["name"]: r for r in pg.compare(
            {"slow": 100, "fast": 100, "same": 100, "gone": 1}, {"slow": 125, "fast": 70, "same": 105, "new": 1}, 10)}
        self.assertEqual(rows["slow"]["status"], "slower")
        self.assertAlmostEqual(rows["slow"]["change"], 25.0)
        self.assertEqual(rows["fast"]["status"], "faster")
        self.assertEqual(rows["same"]["status"], "same")
        self.assertEqual(rows["new"]["status"], "new")
        self.assertEqual(rows["gone"]["status"], "gone")

    def test_threshold_is_strict(self):
        self.assertEqual(pg.compare({"x": 100}, {"x": 110}, 10)[0]["status"], "same")
        self.assertEqual(pg.compare({"x": 100}, {"x": 110.1}, 10)[0]["status"], "slower")

    def test_min_time_ignores_tiny(self):
        self.assertEqual(pg.compare({"x": 1}, {"x": 5}, 10, min_time=10)[0]["status"], "tiny")

    def test_fmt(self):
        self.assertEqual(pg.fmt_ns(1500), "1.5 µs")
        self.assertEqual(pg.fmt_ns(2.5e6), "2.5 ms")
        self.assertEqual(pg.fmt_ns(12), "12 ns")


if __name__ == "__main__":
    unittest.main()
