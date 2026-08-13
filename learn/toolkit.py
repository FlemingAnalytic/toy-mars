"""Printing helpers shared by every lesson. No mission logic lives here.

This file exists for two reasons. The obvious one: twelve lessons that each
redefine the same three print helpers would be twelve copies to keep in step.
The less obvious one: it is your first Python module. Every lesson starts with

    from toolkit import head, show, try_this

which works because Python puts the *directory of the script you ran* on the
import path. Run ``python3 learn/lesson01_where_things_are.py`` from anywhere
and ``learn/`` is searched for ``toolkit.py``, so the import resolves. That is
the whole mechanism behind ``import`` - a name, and a list of places to look.
"""

from __future__ import annotations

import textwrap

WIDTH = 72


def head(title: str) -> None:
    """A section heading, so a long run reads as chapters and not a wall."""
    print()
    print(title)
    print("-" * min(len(title), WIDTH))


def show(label: str, value: object, unit: str = "") -> None:
    """One aligned ``label ... value`` line.

    ``f"{label:<28}"`` is an f-string with a format spec: pad `label` on the
    right to 28 characters. It is how you get a column without counting
    spaces by hand.
    """
    suffix = f" {unit}" if unit else ""
    # An over-long label would otherwise run straight into its value with no
    # space at all, which is the sort of thing you only notice once it has
    # already shipped. max() guarantees the gap.
    gap = " " * max(2, 34 - len(label))
    print(f"  {label}{gap}{value}{suffix}")


def bar(fraction: float, width: int = 24) -> str:
    """A text meter. ``fraction`` is 0.0 to 1.0 and is clamped to that range."""
    filled = round(max(0.0, min(1.0, fraction)) * width)
    return "[" + "#" * filled + "." * (width - filled) + "]"


def try_this(text: str) -> None:
    """Print the exercises at the end of a lesson.

    ``textwrap.dedent`` removes the *common* leading whitespace from a
    triple-quoted block - the indentation that only exists because the string
    sits inside a function. Anything indented further than its neighbours,
    like the second line of a numbered point, keeps that extra indent.
    """
    print()
    print("TRY THIS")
    print("-" * 8)
    for line in textwrap.dedent(text).strip("\n").splitlines():
        print("  " + line)
    print()
