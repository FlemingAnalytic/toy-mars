# Toy Mars

A twelve-lesson introduction to everything this mission is made of, in plain
Python, for somebody who has not seen most of it before.

The real system is 3,700 lines across sixteen modules, with real elliptic
curve cryptography, a real database, a real HTTP API and a ROS 2 deployment.
It is not a good first read. These twelve files are: each one is a single
idea, runs on its own in under a second, prints output you can argue with,
and ends by naming the file in `marsnet/` where the grown-up version lives.

Nothing here imports `marsnet`. Nothing here needs anything installed —
Python 3.11 or newer and the standard library. Read a lesson, run it, break
it, run it again.

```bash
python3 learn/lesson01_where_things_are.py     # one lesson
python3 learn/run_all.py                       # all twelve, in order
python3 learn/run_all.py 7 8                   # just these two
```

## Or read it as a book

The same twelve programs, with their full listings, the output they produce
and their exercises, set as a book:

- **[toy-mars.pdf](https://fleminganalytic.com/mars/toy-mars.pdf)** — the PDF, set for print.
- **[toy-mars.html](https://fleminganalytic.com/mars/toy-mars.html)** — the same book as one web page.

Every chapter is generated from the program it describes — the prose is the
module docstring, the listing is the source file, and the output is captured
by running it. The book cannot disagree with the code, because it is built
out of it. So the listings in the book are the files sitting next to this
README, and the output printed there is what they will print for you.

---

## The course

| # | File | The idea | Python you meet | Real code |
|---|------|----------|-----------------|-----------|
| 1 | [lesson01_where_things_are.py](lesson01_where_things_are.py) | At time *t*, where is everything? A rover on a spinning planet, a relay falling around it. | tuples, `math`, f-strings, constants | `marsnet/orbit.py` |
| 2 | [lesson02_can_they_see_each_other.py](lesson02_can_they_see_each_other.py) | Radio goes in straight lines and Mars is in the way. Written wrong first, on purpose. | boolean functions, early returns, vector maths by hand | `marsnet/orbit.py` |
| 3 | [lesson03_the_visibility_graph.py](lesson03_the_visibility_graph.py) | There is no network diagram — there is a function from time to a diagram. | `dict`, `set`, `@dataclass`, nested loops | `marsnet/orbit.py` |
| 4 | [lesson04_finding_a_route.py](lesson04_finding_a_route.py) | Breadth-first search from a rover to Earth. The daisy chain nobody implemented. | `heapq`, paths as lists, custom exceptions | `marsnet/routing.py` |
| 5 | [lesson05_light_takes_time.py](lesson05_light_takes_time.py) | Six minutes of silence, and every operational habit that follows from it. | `divmod`, sorting tuples, modelling time as a float | `marsnet/network.py` |
| 6 | [lesson06_store_and_forward.py](lesson06_store_and_forward.py) | When there is no route, keep the data and wait. Priority, TTL, and what to throw away. | `heapq`, `dataclass(order=True)`, `field(compare=False)`, `__len__` | `marsnet/routing.py` |
| 7 | [lesson07_sealing_a_message.py](lesson07_sealing_a_message.py) | Every relay is hostile. Seal the message, not the network. Four attacks, four refusals. | `hashlib`, `hmac`, bytes vs str, canonical JSON | `marsnet/crypto.py` |
| 8 | [lesson08_replay_and_freshness.py](lesson08_replay_and_freshness.py) | The attack where nothing is forged: play yesterday's valid command again. | sets, set comprehensions, exceptions | `marsnet/crypto.py` |
| 9 | [lesson09_power_budget.py](lesson09_power_budget.py) | Sunlight, dust and a battery. The storm that takes the fleet dark. | numeric integration, clamping, closures | `marsnet/environment.py`, `nodes/rover.py` |
| 10 | [lesson10_rover_state_machine.py](lesson10_rover_state_machine.py) | A machine that has to be safe with the nearest human six minutes away. | `StrEnum`, guard clauses, dispatch dicts, `tick(dt)` | `marsnet/nodes/rover.py` |
| 11 | [lesson11_who_may_do_what.py](lesson11_who_may_do_what.py) | Four roles, checked against the database on every request, and every refusal written down. | set unions, capability matrices, `scrypt` | `marsnet/api/auth.py` |
| 12 | [lesson12_the_whole_mission.py](lesson12_the_whole_mission.py) | All eleven, composed. One core sample, start to finish, with a hostile station in the middle. | importing your own modules, discrete-event loops | `marsnet/network.py` |

Lessons 1–4 build on each other and are best read in order. 5 and 6 stand
alone. 7 and 8 are a pair. 9, 10 and 11 are independent of everything before
them. 12 imports from 4, 6, 7, 8, 10 and 11, so read those first.

`toolkit.py` is three printing helpers, shared by all twelve. It is also
your first Python module: every lesson starts with `from toolkit import ...`,
which works because Python searches the directory of the script you ran.

---

## How to actually learn from this

Reading code teaches you what it does. Breaking it teaches you why it is
like that. Every lesson ends with a **TRY THIS** block of four or five
exercises, and they are the point of the exercise — most of them are
"remove this safeguard and watch what an attacker can now do".

The ones worth doing even if you skip the rest:

- **Lesson 2, exercise 3** — two relays on opposite sides of Mars. That one
  boolean is what makes lesson 4's daisy chain possible at all.
- **Lesson 7, exercise 3** — replace `hmac.compare_digest` with `==`.
  Everything still passes. Then work out what you broke and why no test
  would catch it.
- **Lesson 8, exercise 4** — move the replay check to the top of the
  validation order and mount the lockout attack. An attacker with no keys
  silences a rover they cannot forge for.
- **Lesson 9, exercise 1** — set the radioisotope heaters to zero watts and
  re-run the latitude table. Nine watts of free heat move the survival line
  by tens of degrees.
- **Lesson 11, exercise 1** — put the role inside the token and watch a
  revoked admin keep their access.

---

## What is deliberately fake

Being clear about this matters, because a toy that quietly pretends to be
the real thing teaches the wrong lesson.

**The cryptography in lesson 7 is not real cryptography.** It signs with
HMAC and "encrypts" with a keystream pulled from SHA-256, using a shared
secret derived from a node's name. It is enough to demonstrate what a sealed
envelope *is* using nothing but the standard library, and you must not ship
anything like it. A shared secret is fatal for this threat model: anyone who
can verify can also forge, so every relay that checks a signature could
manufacture one. The real system uses Ed25519 signatures — a private key
signs, a public key verifies — and X25519 key agreement with a fresh
ephemeral key per envelope, so recovering a rover's long-term key next year
still does not decrypt today's traffic. Lesson 7 says all this again in its
docstring, at more length.

**The orbits are circular and equatorial.** The real `marsnet/orbit.py`
carries inclination and right ascension of the ascending node, so it flies
polar relays too. Circular orbits answer the question the mission actually
asks — *is there a path right now, and if not, when* — correctly.

**Mars–Earth range is a cosine, not an ephemeris.** Same in the real code.
Swapping in SPICE would mean replacing two functions.

**The marzite abundance model is invented.** Marzite is not a mineral. The
depth response, the spatial clustering and the parts-per-billion threshold
are a plausible-looking fiction that gives the mission something to look
for. Everything around it — the drill envelope, the carousel, the energy
cost of an assay — behaves like the real article.

**The power model is an empirical fit,** not radiative transfer. It is tuned
to reproduce the operational behaviour: roughly two thirds of top-of-
atmosphere flux on a clear sol, a few percent in a severe storm. Those few
percent are the entire difference between a fleet that wakes up and one that
does not, which is why the fit is where it is.

---

## After the twelve

The real system is not here — these twelve programs are deliberately
standalone, and nothing in them imports `marsnet`. What follows is the
reading order for that codebase, and it is also a fair map of what each
lesson was preparing you for. The mission itself is at <https://fleminganalytic.com/mars/>.

Read the real modules in this order — it is roughly the order a byte travels:

1. `marsnet/config.py` — the topology and the constants, all in one place.
2. `marsnet/orbit.py` — lessons 1–3, with inclination.
3. `marsnet/routing.py` — lesson 4 and lesson 6, together.
4. `marsnet/crypto.py` — lessons 7 and 8, done properly. Read `Opener._open`
   line by line; the order of its checks is the whole security argument.
5. `marsnet/nodes/rover.py` — lessons 9 and 10, in earnest.
6. `marsnet/network.py` — lesson 12. You will recognise `step()`.
7. `marsnet/api/` — lesson 11, over HTTP.

Then run the real thing:

```bash
.venv/bin/python scripts/export_trace.py    # a scripted mission -> dist/trace.json
.venv/bin/python scripts/build_viz.py       # -> dist/mission-scope.html
open dist/mission-scope.html
```
