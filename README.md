# Toy Mars

Six rovers are prospecting for a rare crystal on Mars. Every byte they send
home crosses hardware nobody on the mission controls, and the weather can
take the whole fleet off the air for days.

This is a twelve-program introduction to the system that keeps the science
honest anyway — orbits, routing, light delay, sealed envelopes, replay
defence, power budgets, autonomy and access control — built up one idea at a
time, in plain Python.

**No dependencies.** Python 3.11 or newer and the standard library. No
packages to install, no virtual environment, no network. A test in this
repository exists purely to keep that true.

```bash
git clone https://github.com/FlemingAnalytic/toy-mars.git
cd toy-mars

python3 lesson01_where_things_are.py   # one lesson
python3 run_all.py                     # all twelve, in order
python3 run_all.py 7 8                 # just these two
```

Or read it as a book: **[toy-mars.pdf](toy-mars.pdf)** — 95 pages, all twelve
programs with their full listings, the output they produce, and the
exercises.

---

## The twelve

| # | Program | The idea | Python you meet |
|---|---------|----------|-----------------|
| 1 | [lesson01_where_things_are.py](lesson01_where_things_are.py) | At time *t*, where is everything? A rover on a spinning planet, a relay falling around it. | tuples, `math`, f-strings |
| 2 | [lesson02_can_they_see_each_other.py](lesson02_can_they_see_each_other.py) | Radio goes in straight lines and Mars is in the way. Written wrong first, on purpose. | boolean functions, early returns, vector maths by hand |
| 3 | [lesson03_the_visibility_graph.py](lesson03_the_visibility_graph.py) | There is no network diagram — there is a function from time to a diagram. | `dict`, `set`, `@dataclass` |
| 4 | [lesson04_finding_a_route.py](lesson04_finding_a_route.py) | Breadth-first search from a rover to Earth. The daisy chain nobody implemented. | `heapq`, paths as lists, custom exceptions |
| 5 | [lesson05_light_takes_time.py](lesson05_light_takes_time.py) | Six minutes of silence, and every operational habit that follows from it. | `divmod`, sorting tuples, time as a float |
| 6 | [lesson06_store_and_forward.py](lesson06_store_and_forward.py) | When there is no route, keep the data and wait. Priority, TTL, what to throw away. | `heapq`, `dataclass(order=True)`, `field(compare=False)` |
| 7 | [lesson07_sealing_a_message.py](lesson07_sealing_a_message.py) | Every relay is hostile. Seal the message, not the network. Four attacks, four refusals. | `hashlib`, `hmac`, bytes vs str, canonical JSON |
| 8 | [lesson08_replay_and_freshness.py](lesson08_replay_and_freshness.py) | The attack where nothing is forged: play yesterday's valid command again. | sets, set comprehensions, exceptions |
| 9 | [lesson09_power_budget.py](lesson09_power_budget.py) | Sunlight, dust and a battery. The storm that takes the fleet dark. | numeric integration, clamping, closures |
| 10 | [lesson10_rover_state_machine.py](lesson10_rover_state_machine.py) | A machine that has to be safe with the nearest human six minutes away. | `StrEnum`, guard clauses, dispatch dicts |
| 11 | [lesson11_who_may_do_what.py](lesson11_who_may_do_what.py) | Four roles, checked on every request, and every refusal written down. | set unions, capability matrices, `scrypt` |
| 12 | [lesson12_the_whole_mission.py](lesson12_the_whole_mission.py) | All eleven, composed. One core sample, start to finish, with a hostile station in the middle. | importing your own modules, discrete-event loops |

1–4 build on each other and are best read in order. 5 and 6 stand alone. 7
and 8 are a pair. 9, 10 and 11 are independent of everything before them. 12
imports from 4, 6, 7, 8, 10 and 11, so read those first.

`toolkit.py` is three printing helpers shared by all twelve. It is also your
first Python module: every lesson starts with `from toolkit import ...`,
which works because Python searches the directory of the script you ran.

---

## How to actually learn from this

Reading code teaches you what it does. Breaking it teaches you why it is like
that. Every program ends with a **TRY THIS** block, and most of the exercises
are some version of *remove this safeguard and watch what an attacker can now
do*.

The five worth doing even if you skip the rest:

- **Lesson 2, exercise 3** — two relays on opposite sides of Mars. That one
  boolean is what makes lesson 4's daisy chain possible at all.
- **Lesson 7, exercise 3** — replace `hmac.compare_digest` with `==`.
  Everything still passes. Then work out what you broke, and why no test
  would catch it.
- **Lesson 8, exercise 4** — move the replay check to the top of the
  validation order and mount the lockout attack. An attacker holding no keys
  silences a rover they cannot forge for.
- **Lesson 9, exercise 1** — set the radioisotope heaters to zero watts and
  re-run the latitude table. Nine watts of free heat move the survival line
  by tens of degrees.
- **Lesson 11, exercise 1** — put the role inside the token and watch a
  revoked admin keep their access.

---

## The book

```bash
python3 book/build_book.py --lessons . --template book/template.html --out-dir .
```

Writes `toy-mars.html` and, if WeasyPrint or Chrome is installed,
`toy-mars.pdf`. `--no-pdf` skips the renderer entirely.

Nothing in the book is transcribed. Each chapter's prose *is* the program's
docstring, the listing *is* the source file, and the terminal output *is*
what that program printed when the book was built — captured by running it.
A book of program output assembled by hand is a book of claims; one that
cannot disagree with the programs is evidence.

---

## What is real and what is not

Marzite is not a mineral. The mission, the six rovers and their landing sites
are invented.

Almost everything else is not. The orbital mechanics, the light delay, the
routing, the cryptographic construction, the 2018 dust storm that ended
*Opportunity*, and the radioisotope heater units that kept its predecessors
alive through six Martian winters are all real, and are modelled here because
the mission does not make sense without them.

**The cryptography in lesson 7 is a toy and says so at length.** It signs with
HMAC and "encrypts" with a keystream from a hash, using a secret derived from
a node's name. That is enough to demonstrate what a sealed envelope *is* using
nothing but the standard library, and you must not ship anything like it: a
shared secret is fatal for this threat model, because anyone who can verify
can also forge. The system it is modelled on uses Ed25519 signatures and
X25519 key agreement with a fresh ephemeral key per envelope. Lesson 7
explains the difference in full before showing you a line of it.

The orbits here are circular and equatorial, the Earth–Mars distance is a
cosine rather than an ephemeris, and the power model is an empirical fit
rather than radiative transfer. Appendix A of the book covers each of these
and what it costs.

---

## Where this came from

These programs are the teaching edition of **marsnet**, a working
delay-tolerant mission control system: six rovers, five orbiting relays,
three Earth receive sites, end-to-end encryption that assumes every relay is
hostile, a real power and thermal model, and an operator API with four roles.
Each lesson ends by naming the module it is modelled on. That system is not
public, but you can watch it run:

- **[fleminganalytic.com/mars](https://fleminganalytic.com/mars)** — the
  mission, with narrated walkthroughs
- **[/mars/scope.html](https://fleminganalytic.com/mars/scope.html)** — a
  recorded run: orbits, traffic, marzite finds, the storm, the tamper log
- **[/mars/consoles.html](https://fleminganalytic.com/mars/consoles.html)** —
  the four seats the mission is run from
- **[/mars/live.html](https://fleminganalytic.com/mars/live.html)** — the live
  console. Sign in as `test` / `1Marzite` and command a rover; the server
  accepts it, refuses the depth, or refuses you, and writes down which.

---

## Licence

MIT. See [LICENSE](LICENSE).
