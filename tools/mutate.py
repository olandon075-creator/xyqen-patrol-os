#!/usr/bin/env python3
"""AST mutation testing for the safety-critical Patrol OS modules (WS2).

No mutmut/pytest in this environment and no spending/installs, so this
is a small deterministic mutator. It NEVER mutates the real tree: each
module gets a scratch copy of the repo under /tmp, one mutant is
applied there, the module's targeted test subset runs there, and the
original source is restored before the next mutant.

Mutant operators (one per mutant):
  cmp     < <= > >= == != in/not-in is/is-not  -> boundary/negated op
  bool    and <-> or
  arith   + <-> -, * -> /, / -> *
  const   numeric literal n -> n+1 (bool excluded)
  boolconst True <-> False
  not     `not x` -> `x`

Sampling: all mutants are enumerated in (line, col, kind) order; with
--sample N a deterministic stride picks N spread across the file, so
before/after runs use the IDENTICAL mutant set and kill rates compare.

A mutant is KILLED if the targeted subset fails/errors/times out,
SURVIVED if it passes. Equivalent mutants (e.g. in dead/logging code)
can survive legitimately; survivors are listed for human triage, and
each non-equivalent survivor should gain a test.

Usage:
  python3 tools/mutate.py                 # all 4 modules, sample 120
  python3 tools/mutate.py --sample 0      # every mutant (slow)
  python3 tools/mutate.py --module governor --json out.json
SIM/MOCK ONLY; caps and real adapter untouched (scratch copies only).
"""
import argparse
import ast
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULES = {
    "governor": ("patrol_os/governor.py",
                 ["test_adversarial_governor", "test_cycle5_governor",
                  "test_patrol_os_v0",
                  "test_ws2_mutation"]),
    "obstacle": ("patrol_os/obstacle.py",
                 ["test_cycle2_voxel", "test_cycle4_gate",
                 "test_ws2_mutation"]),
    "nav2_bridge": ("patrol_os/nav2_bridge.py",
                    ["test_nav2_bridge", "test_cycle2_nav2",
                     "test_cycle4_nav2", "test_cycle5_nav2",
                    "test_ws2_mutation"]),
    "perception": ("patrol_os/perception.py",
                   ["test_perception_behaviors", "test_cycle2_perception",
                    "test_cycle4_perception", "test_cycle5_perception",
                   "test_ws2_mutation"]),
}
CMP_SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE,
            ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
            ast.In: ast.NotIn, ast.NotIn: ast.In,
            ast.Is: ast.IsNot, ast.IsNot: ast.Is}
ARITH_SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add,
              ast.Mult: ast.Div, ast.Div: ast.Mult}


def enumerate_mutants(src):
    """[(line, col, kind, detail)] in deterministic order."""
    tree = ast.parse(src)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for i, op in enumerate(node.ops):
                if type(op) in CMP_SWAP:
                    out.append((node.lineno, node.col_offset, "cmp",
                                f"{type(op).__name__}->"
                                f"{CMP_SWAP[type(op)].__name__} op{i}"))
        elif isinstance(node, ast.BoolOp):
            out.append((node.lineno, node.col_offset, "bool",
                        f"{type(node.op).__name__}->"
                        f"{'Or' if isinstance(node.op, ast.And) else 'And'}"))
        elif isinstance(node, (ast.BinOp, ast.AugAssign)):
            if type(node.op) in ARITH_SWAP:
                out.append((node.lineno, node.col_offset, "arith",
                            f"{type(node.op).__name__}->"
                            f"{ARITH_SWAP[type(node.op)].__name__}"))
        elif isinstance(node, ast.Constant):
            if isinstance(node.value, bool):
                out.append((node.lineno, node.col_offset, "boolconst",
                            f"{node.value}->{not node.value}"))
            elif isinstance(node.value, (int, float)):
                out.append((node.lineno, node.col_offset, "const",
                            f"{node.value!r}->{node.value + 1!r}"))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            out.append((node.lineno, node.col_offset, "not", "not x->x"))
    # ast.walk is BFS; sort for stable line order. Duplicate
    # (line,col,kind,detail) can occur for chained compares' ops with
    # same detail index only if distinct -- keep all, index disambiguates.
    out.sort()
    return out


class _Applier(ast.NodeTransformer):
    """Apply exactly the mutant identified by (line,col,kind,detail),
    the n-th match of that key (occurrence)."""

    def __init__(self, key, occurrence):
        self.key = key
        self.occurrence = occurrence
        self.seen = 0
        self.applied = False

    def _hit(self, node, kind, detail):
        if (node.lineno, node.col_offset, kind, detail) != self.key:
            return False
        self.seen += 1
        if self.seen - 1 == self.occurrence:
            self.applied = True
            return True
        return False

    def visit_Compare(self, node):
        self.generic_visit(node)
        for i, op in enumerate(node.ops):
            if type(op) in CMP_SWAP:
                detail = (f"{type(op).__name__}->"
                          f"{CMP_SWAP[type(op)].__name__} op{i}")
                if self._hit(node, "cmp", detail):
                    node.ops[i] = CMP_SWAP[type(op)]()
        return node

    def visit_BoolOp(self, node):
        self.generic_visit(node)
        detail = (f"{type(node.op).__name__}->"
                  f"{'Or' if isinstance(node.op, ast.And) else 'And'}")
        if self._hit(node, "bool", detail):
            node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        return node

    def _arith(self, node):
        self.generic_visit(node)
        if type(node.op) in ARITH_SWAP:
            detail = (f"{type(node.op).__name__}->"
                      f"{ARITH_SWAP[type(node.op)].__name__}")
            if self._hit(node, "arith", detail):
                node.op = ARITH_SWAP[type(node.op)]()
        return node

    visit_BinOp = _arith
    visit_AugAssign = _arith

    def visit_Constant(self, node):
        if isinstance(node.value, bool):
            if self._hit(node, "boolconst",
                         f"{node.value}->{not node.value}"):
                node.value = not node.value
        elif isinstance(node.value, (int, float)):
            if self._hit(node, "const",
                         f"{node.value!r}->{node.value + 1!r}"):
                node.value = node.value + 1
        return node

    def visit_UnaryOp(self, node):
        self.generic_visit(node)
        if isinstance(node.op, ast.Not) and self._hit(node, "not", "not x->x"):
            return node.operand
        return node


def apply_mutant(src, key, occurrence):
    tree = ast.parse(src)
    applier = _Applier(key, occurrence)
    tree = applier.visit(tree)
    if not applier.applied:
        raise RuntimeError(f"mutant not applied: {key} #{occurrence}")
    ast.fix_missing_locations(tree)
    return ast.unparse(tree) + "\n"


def sample(mutants, n):
    if not n or n >= len(mutants):
        return list(enumerate(mutants))
    stride = len(mutants) / n
    picked = [int(i * stride) for i in range(n)]
    return [(i, mutants[i]) for i in picked]


def run_module(name, sample_n, timeout):
    rel, tests = MODULES[name]
    src = open(os.path.join(REPO, rel), encoding="utf-8").read()
    mutants = enumerate_mutants(src)
    picked = sample(mutants, sample_n)
    # occurrence index per key, in enumeration order
    occ = {}
    occ_of = []
    for m in mutants:
        occ_of.append(occ.get(m, 0))
        occ[m] = occ.get(m, 0) + 1
    work = tempfile.mkdtemp(prefix=f"mutate-{name}-", dir="/tmp")
    try:
        shutil.copytree(
            REPO, work, dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(
                ".git", "__pycache__", "*.png", "*.apk"))
        target = os.path.join(work, rel)
        results = []
        for idx, key in picked:
            mutated = apply_mutant(src, key, occ_of[idx])
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(mutated)
            try:
                proc = subprocess.run(
                    [sys.executable, "-m", "unittest", *tests],
                    cwd=work, capture_output=True, text=True,
                    timeout=timeout)
                killed = proc.returncode != 0
                note = "" if killed else "SURVIVED"
            except subprocess.TimeoutExpired:
                killed, note = True, "timeout"
            results.append({"index": idx, "line": key[0], "col": key[1],
                            "kind": key[2], "detail": key[3],
                            "killed": killed, "note": note,
                            "source": src.splitlines()[key[0] - 1].strip()})
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(src)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    killed = sum(r["killed"] for r in results)
    return {"module": name, "path": rel, "tests": tests,
            "mutants_total": len(mutants), "mutants_run": len(results),
            "killed": killed, "survived": len(results) - killed,
            "kill_rate": round(killed / len(results), 4) if results else None,
            "survivors": [r for r in results if not r["killed"]]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sample", type=int, default=120,
                    help="mutants per module (0 = all)")
    ap.add_argument("--module", choices=sorted(MODULES))
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--json", metavar="PATH")
    args = ap.parse_args(argv)
    names = [args.module] if args.module else sorted(MODULES)
    with ThreadPoolExecutor(max_workers=len(names)) as pool:
        reports = list(pool.map(
            lambda n: run_module(n, args.sample, args.timeout), names))
    for r in reports:
        print(f"{r['module']:12s} {r['path']}: killed "
              f"{r['killed']}/{r['mutants_run']} "
              f"({r['kill_rate']:.1%}) of {r['mutants_total']} mutants; "
              f"tests={','.join(r['tests'])}")
        for s in r["survivors"]:
            print(f"  SURVIVED L{s['line']} {s['kind']} {s['detail']}: "
                  f"{s['source'][:110]}")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(reports, fh, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
