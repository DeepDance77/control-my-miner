#!/usr/bin/env python3
"""Prueft, dass VERSION, backend/pyproject.toml, service.VERSION und frontend/package.json dieselbe Version tragen
(und mit --tag vX.Y.Z, dass der Git-Tag passt)."""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(p: str) -> str:
    with open(os.path.join(ROOT, p), encoding="utf-8") as fh:
        return fh.read()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag")
    a = ap.parse_args()
    v = read("VERSION").strip()
    found = {
        "backend/pyproject.toml": re.search(r'^version = "([^"]+)"', read("backend/pyproject.toml"), re.M).group(1),
        "backend/cmm/service.py": re.search(r'^VERSION = "([^"]+)"', read("backend/cmm/service.py"), re.M).group(1),
        "frontend/package.json": json.loads(read("frontend/package.json"))["version"],
    }
    bad = {k: x for k, x in found.items() if x != v}
    if a.tag and a.tag.lstrip("v") != v:
        bad["git tag"] = a.tag
    if bad:
        print(f"VERSION ist {v}, abweichend: {bad}")
        return 1
    print("Version", v, "ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
