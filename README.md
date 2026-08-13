# Toy Mars

A twelve-lesson introduction to a Mars mission control system, in plain
Python. Six rovers prospecting for marzite crystal, every byte they send
home crossing hardware nobody on the mission controls, and a six-minute
one-way light delay to the nearest person who could help.

Python 3.11 or newer. Nothing to install — the lessons import only the
standard library, and nothing here imports the real system.

```bash
cd toy-mars
python3 learn/lesson01_where_things_are.py     # one lesson
python3 learn/run_all.py                       # all twelve, ~1 second
python3 learn/run_all.py 7 8                   # just these two
```

Start with **[learn/README.md](learn/README.md)** — it has the table of all
twelve, which ones depend on which, and the five exercises worth doing even
if you skip the rest.

## The same thing as a book

Every program here is reproduced in full in a book generated from these
files — the prose is each program's docstring, the listing is the source,
and the output is what the program printed when the book was built.

- The PDF: <https://fleminganalytic.com/mars/toy-mars.pdf>
- In the browser: <https://fleminganalytic.com/mars/toy-mars.html>

## Where this came from

These twelve programs are a teaching extract from a working Mars mission
control system — the real one has real elliptic curve cryptography, a
database, an HTTP API and a ROS 2 deployment, and is not a good first read.
The system itself, with a live operator console, a mission scope and four
recorded consoles, is at <https://fleminganalytic.com/mars/>. None of it is needed to run anything
here, and nothing here imports it.

The cryptography in lesson 7 is a standard-library stand-in and must not be
shipped; lesson 7 and the book's Appendix A are explicit about what else is
deliberately fake, and why.

## Licence

MIT — see [LICENSE](LICENSE). Use these files in a class, fork them, rewrite
them, publish what you make of them. The licence covers the twelve programs
and this README, which is all that is here; the mission system they were
extracted from is not distributed and is not covered by it.

Copyright © 2026 Fleming Analytic Resources, Inc.
