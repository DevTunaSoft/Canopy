#!/usr/bin/env python3
"""Insert / remove the measurement-only first-open probe in main.cpp.

Idempotent, and it never touches anything else in the file. `--revert` removes
the block again; `git status` is the check that the tree is back to the commit.
"""
import argparse
import sys
from pathlib import Path

BEGIN = "    // CANOPY_PANEL_PROBE_BEGIN"
END = "    // CANOPY_PANEL_PROBE_END\n"
ANCHOR = '    startupStage.mark("event_loop_enter");\n'


def main(argv=None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("main_cpp")
    p.add_argument("--snippet", required=True)
    p.add_argument("--revert", action="store_true")
    args = p.parse_args(argv)

    path = Path(args.main_cpp)
    text = path.read_text(encoding="utf-8")
    has_block = BEGIN in text

    if args.revert:
        if not has_block:
            print("no probe block present")
            return 0
        start = text.index(BEGIN)
        end = text.index(END, start) + len(END)
        path.write_text(text[:start] + text[end:], encoding="utf-8")
        print("removed")
        return 0

    if has_block:
        print("probe block already present")
        return 0
    if text.count(ANCHOR) != 1:
        print(f"anchor count is {text.count(ANCHOR)}, refusing", file=sys.stderr)
        return 2
    snippet = Path(args.snippet).read_text(encoding="utf-8")
    path.write_text(text.replace(ANCHOR, snippet + ANCHOR), encoding="utf-8")
    print("inserted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
