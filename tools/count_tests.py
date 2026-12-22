#!/usr/bin/env python3
"""Authoritative test counts for Patrol OS (WS2 test-suite truth).

Counts what `python3 -m unittest discover` would actually collect,
per suite and per file, WITHOUT running the tests. This is the single
source of truth for test-count claims in README/CLAIMS/FINAL-REPORT:
docs must either quote this script's output (with date) or point here.

Suites (discover roots):
  root     .              test_*.py
  tools    tools/         test_*.py
  hardware hardware/      test_*.py   (sensitivity model)
  bench    hardware/bench test_*.py

Also reported, because they make naive `grep -c 'def test'` counts lie:
  - pytest-style module-level `test_*` functions NOT wrapped in a
    TestCase: unittest discover silently never runs them (counted
    separately as `uncollected_pytest_style`, never in the total).
  - @unittest.expectedFailure / @unittest.skip* decorated tests:
    collected and counted, but flagged so "N green" claims can say
    how many are expected-failures/skips rather than plain passes.
  - subTest() calls are NOT separate tests and are not counted.

Usage:
  python3 tools/count_tests.py            # human table
  python3 tools/count_tests.py --json     # machine-readable
  python3 tools/count_tests.py --check N  # exit 1 unless total == N
                                          # (for doc-claim verification)
SIM/MOCK ONLY. Imports test modules (collection only); runs nothing.
"""
import argparse
import ast
import json
import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUITES = [
    ("root", "."),
    ("tools", "tools"),
    ("hardware", "hardware"),
    ("bench", os.path.join("hardware", "bench")),
]


def _flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _flatten(item)
        else:
            yield item


def _ast_flags(path):
    """pytest-style uncollected functions + expectedFailure/skip counts."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=path)
    pytest_style = []
    expected_failures = 0
    skips = 0
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) \
                and node.name.startswith("test_"):
            pytest_style.append(node.name)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                name = ast.unparse(dec)
                if "expectedFailure" in name:
                    expected_failures += 1
                elif "skip" in name:
                    skips += 1
    return pytest_style, expected_failures, skips


def count_suite(name, rel):
    start = os.path.join(REPO, rel)
    loader = unittest.TestLoader()
    # top_level_dir=REPO for root so module names match a plain
    # `unittest discover` from the repo root; sub-suites discover
    # in-place exactly as `discover -s <dir>` does.
    suite = loader.discover(start, pattern="test_*.py",
                            top_level_dir=start)
    per_file = {}
    for case in _flatten(suite):
        mod = type(case).__module__
        per_file[mod] = per_file.get(mod, 0) + 1
    files = {}
    uncollected = {}
    ef = sk = 0
    for fn in sorted(os.listdir(start)):
        if not (fn.startswith("test_") and fn.endswith(".py")):
            continue
        mod = fn[:-3]
        pytest_style, e, s = _ast_flags(os.path.join(start, fn))
        # A module-level test_* function is only "uncollected" if no
        # TestCase method of the same name wraps it.
        collected_names = {
            c._testMethodName for c in _flatten(suite)
            if type(c).__module__ == mod}
        loose = [n for n in pytest_style if n not in collected_names]
        if loose:
            uncollected[mod] = loose
        ef += e
        sk += s
        files[mod] = per_file.get(mod, 0)
    return {
        "suite": name,
        "dir": rel,
        "total": sum(files.values()),
        "files": files,
        "expected_failures": ef,
        "skips": sk,
        "uncollected_pytest_style": uncollected,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", type=int, metavar="N",
                    help="exit 1 unless grand total == N")
    args = ap.parse_args(argv)
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    results = [count_suite(n, d) for n, d in SUITES]
    grand = sum(r["total"] for r in results)
    if args.json:
        print(json.dumps({"suites": results, "grand_total": grand},
                         indent=2, sort_keys=True))
    else:
        for r in results:
            print(f"{r['suite']:9s} {r['total']:4d}  ({r['dir']}/"
                  f"test_*.py, {len(r['files'])} files, "
                  f"expectedFailure={r['expected_failures']}, "
                  f"skip={r['skips']})")
            for mod in sorted(r["files"]):
                print(f"    {r['files'][mod]:4d}  {mod}.py")
            for mod, loose in sorted(
                    r["uncollected_pytest_style"].items()):
                print(f"    WARNING {mod}.py: {len(loose)} pytest-style "
                      f"test_* functions NOT collected by unittest: "
                      f"{', '.join(loose)}")
        print(f"{'TOTAL':9s} {grand:4d}  (unittest-collected; "
              f"subTests not counted separately)")
    if args.check is not None and args.check != grand:
        print(f"count_tests: MISMATCH claimed {args.check} != "
              f"actual {grand}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
