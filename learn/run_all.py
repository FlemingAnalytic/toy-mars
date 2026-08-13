#!/usr/bin/env python3
"""Run every lesson in order.

    python3 learn/run_all.py            all twelve, back to back
    python3 learn/run_all.py 4 7        just lessons 4 and 7

Useful for checking the whole course still runs after you have edited
something, and for skimming the output of all of it in one scroll. The
lessons themselves are meant to be read, not just run.
"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def lessons() -> list[Path]:
    return sorted(HERE.glob("lesson*.py"))


def main() -> int:
    wanted = {int(a) for a in sys.argv[1:]} if len(sys.argv) > 1 else None
    chosen = [p for p in lessons()
              if wanted is None or int(p.name[6:8]) in wanted]
    if not chosen:
        print("no lessons matched", file=sys.stderr)
        return 1

    for path in chosen:
        print()
        print("=" * 72)
        print(f"  {path.name}")
        print("=" * 72)
        # run_path executes the file as if it were __main__, so each lesson's
        # `if __name__ == "__main__"` block fires - without spawning twelve
        # separate Python processes.
        try:
            runpy.run_path(str(path), run_name="__main__")
        except SystemExit as exc:
            if exc.code:
                print(f"  {path.name} exited with {exc.code}", file=sys.stderr)
                return int(exc.code)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
