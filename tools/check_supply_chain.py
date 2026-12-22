#!/usr/bin/env python3
"""Supply-chain gate (Lane C, docs/SECURITY-REVIEW.md s9).

Fails closed if:
- requirements.txt gains an installable line that is not an exact
  `name==version --hash=sha256:<64hex>` pin (no ranges, URLs,
  editable installs, index overrides, or option lines at all --
  the mock runtime is stdlib-only and installs nothing);
- docs/sbom.cdx.json is not valid CycloneDX 1.6, a component lacks
  a license, an installed non-stdlib component is unpinned, or an
  optional component claims to be installed;
- patrol_os/ imports a non-stdlib top-level module that is not a
  declared SBOM component (new dependency = SBOM update in the
  same change, per the pinning rule).
Read-only; installs nothing; no network.
"""
import ast
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIN_RE = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s;]+)\s+"
    r"--hash=sha256:([0-9a-f]{64})$")


def check_requirements(text):
    problems, pinned = [], {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        m = PIN_RE.match(line)
        if not m:
            problems.append(
                f"requirements.txt:{lineno}: not an exact "
                f"hash-pinned line: {line[:80]!r}")
            continue
        name = m.group(1).lower().replace("_", "-")
        if name in pinned:
            problems.append(
                f"requirements.txt:{lineno}: duplicate pin {name}")
        pinned[name] = m.group(2)
    return problems, pinned


def check_sbom(sbom, pinned):
    problems = []
    if sbom.get("bomFormat") != "CycloneDX" \
            or sbom.get("specVersion") != "1.6":
        problems.append("sbom: not CycloneDX 1.6")
    components = sbom.get("components")
    if not isinstance(components, list) or not components:
        return problems + ["sbom: no components"], set()
    names = set()
    for comp in components:
        name = comp.get("name", "?")
        names.add(str(name).lower().replace("_", "-"))
        if not comp.get("licenses"):
            problems.append(f"sbom: {name} has no license entry")
        props = {p.get("name"): p.get("value")
                 for p in comp.get("properties", [])}
        installed = props.get("patrol:installed")
        is_pinned = props.get("patrol:pinned")
        if installed not in ("true", "false") \
                or is_pinned not in ("true", "false"):
            problems.append(
                f"sbom: {name} missing patrol:installed/pinned")
            continue
        if comp.get("scope") == "optional" and installed == "true":
            problems.append(
                f"sbom: optional {name} claims installed=true")
        if installed == "true" and is_pinned != "true" \
                and comp.get("bom-ref") != "python-stdlib":
            problems.append(
                f"sbom: installed {name} is not pinned")
        if installed == "true" and comp.get("scope") == "required" \
                and comp.get("bom-ref") != "python-stdlib" \
                and str(name).lower().replace("_", "-") not in pinned:
            problems.append(
                f"sbom: required installed {name} has no "
                "hash-pinned requirements line")
    for name in pinned:
        if name not in names:
            problems.append(
                f"requirements pin {name} not in SBOM components")
    return problems, names


def check_imports(root, sbom_names):
    problems = []
    stdlib = sys.stdlib_module_names
    pkg_dir = os.path.join(root, "patrol_os")
    for fname in sorted(os.listdir(pkg_dir)):
        if not fname.endswith(".py"):
            continue
        with open(os.path.join(pkg_dir, fname),
                  encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            mods = []
            if isinstance(node, ast.Import):
                mods = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) \
                    and node.level == 0 and node.module:
                mods = [node.module.split(".")[0]]
            for mod in mods:
                if mod in stdlib or mod == "patrol_os":
                    continue
                if mod.lower().replace("_", "-") not in sbom_names:
                    problems.append(
                        f"patrol_os/{fname}: non-stdlib import "
                        f"{mod!r} not declared in SBOM")
    return problems


def main(root=ROOT):
    with open(os.path.join(root, "requirements.txt"),
              encoding="utf-8") as f:
        problems, pinned = check_requirements(f.read())
    with open(os.path.join(root, "docs", "sbom.cdx.json"),
              encoding="utf-8") as f:
        sbom = json.load(f)
    sbom_problems, names = check_sbom(sbom, pinned)
    problems += sbom_problems
    problems += check_imports(root, names)
    if problems:
        for p in problems:
            print(f"FAIL {p}")
        return 1
    print(f"supply-chain OK: {len(pinned)} pinned requirement(s), "
          f"{len(names)} SBOM components, patrol_os imports "
          "stdlib-only or SBOM-declared")
    return 0


if __name__ == "__main__":
    sys.exit(main())
