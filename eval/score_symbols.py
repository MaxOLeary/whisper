#!/usr/bin/env python3
import sys
from pathlib import Path

def kept(text):
    out = []
    for line in text.splitlines():
        if not line or line.lstrip()[:1] == "#":
            continue
        out.append(line)
    return out

if len(sys.argv) < 2 or len(sys.argv) > 3:
    sys.exit(1)

here = Path(__file__).resolve().parent
expected_path = Path(sys.argv[2]) if len(sys.argv) == 3 else here / "symbols.txt"
expected = kept(expected_path.read_text())
got = kept(Path(sys.argv[1]).read_text())

if len(expected) != len(got):
    side = "hypothesis" if len(got) < len(expected) else "expected"
    print(f"{side} short: expected {len(expected)} got {len(got)}")
    sys.exit(1)

failed = False
for n, (exp, hyp) in enumerate(zip(expected, got), 1):
    if exp != hyp:
        print(f"{n} expected {exp} got {hyp}")
        failed = True
if failed:
    sys.exit(1)
