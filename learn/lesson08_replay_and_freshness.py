#!/usr/bin/env python3
"""Lesson 8 - The attack where nothing is forged.

    python3 learn/lesson08_replay_and_freshness.py

Lesson 7 made a message impossible to read, edit or forge. There is one
attack left that needs none of those things: record a valid message and send
it again later.

    "drive 300 metres on bearing 090"

Perfectly signed. Perfectly authentic. The rover really did receive that
command from the real mission control - yesterday, before it drove to the
edge of a canyon. Play it back today and the rover drives off the edge, and
every cryptographic check passes on the way.

The defence is a sequence number and a memory of what has already been seen.
Getting it right is harder than it looks, because deep space reorders and
duplicates traffic legitimately.

Python you will meet
    sets, dicts of sets, set comprehensions, custom exceptions, and the
    difference between "I have not seen this" and "this is new"

Mars you will meet
    the sliding replay window, freshness bounds, and the order-of-checks
    rule that keeps a forgery from locking out the real sender

The real thing
    marsnet/crypto.py (ReplayGuard, Opener._open)
"""

from __future__ import annotations

from toolkit import head, show, try_this


class ReplayDetected(Exception):
    pass


class StaleEnvelope(Exception):
    pass


# ---- the wrong answer -------------------------------------------------------


class StrictCounter:
    """"Only accept a sequence number higher than the last one."

    This is what everybody writes first, and on a local network it works
    fine. On a deep-space link it throws away real data, because packets do
    not arrive in the order they were sent: they take different routes
    through different relays, sit in different spools for different lengths
    of time, and arrive shuffled.
    """

    def __init__(self) -> None:
        self.high: dict[str, int] = {}

    def check(self, src: str, seq: int) -> None:
        if src in self.high and seq <= self.high[src]:
            raise ReplayDetected(f"{src} seq {seq} <= {self.high[src]}")
        self.high[src] = seq


# ---- the right answer -------------------------------------------------------


class ReplayGuard:
    """A sliding window: accept out of order, refuse twice, refuse ancient.

    Three cases, and each one is a real thing that happens:

    * ``seq`` beyond the high-water mark - new traffic. Accept, advance.
    * ``seq`` inside the window and not seen - a straggler that took the
      long way round. Accept exactly once.
    * ``seq`` older than the whole window - either an attacker replaying
      last week's tape, or data so late it is useless. Refuse either way.

    The window is a memory budget: 4096 sequence numbers per source in the
    real system. Remembering everything forever would be the perfect defence
    and an unbounded leak.
    """

    def __init__(self, window: int = 8) -> None:
        self.window = window
        self._high: dict[str, int] = {}
        self._seen: dict[str, set[int]] = {}

    def check_and_record(self, src: str, seq: int) -> None:
        high = self._high.get(src)
        seen = self._seen.setdefault(src, set())

        if high is None:                       # first thing we ever heard
            self._high[src] = seq
            seen.add(seq)
            return

        if seq > high:
            self._high[src] = seq
            seen.add(seq)
            # Forget anything that has fallen out the back of the window.
            # A set comprehension: build a new set from the old one, keeping
            # only what still matters.
            cutoff = seq - self.window
            self._seen[src] = {s for s in seen if s > cutoff}
            return

        if seq <= high - self.window:
            raise ReplayDetected(
                f"{src} seq {seq} is older than the window (high={high})")

        if seq in seen:
            raise ReplayDetected(f"{src} seq {seq} already delivered")

        seen.add(seq)                          # a legitimate straggler


def check_freshness(sent_at: float, now: float, *, max_age_s: float = 10800.0,
                    max_skew_s: float = 300.0) -> None:
    """A second, independent bound: is this message from a plausible time?

    Sequence numbers stop repeats. Freshness stops something else - a
    message held back for a week and released at a chosen moment, and any
    envelope so delayed that acting on it would be wrong even though it is
    genuine.

    The future check is not paranoia about time travel. It catches a
    clock-setting mistake at one end, which would otherwise let an envelope
    stay 'fresh' for years.
    """
    age = now - sent_at
    if age > max_age_s:
        raise StaleEnvelope(f"envelope is {age / 3600:.1f} h old "
                            f"(limit {max_age_s / 3600:.0f} h)")
    if age < -max_skew_s:
        raise StaleEnvelope(f"envelope is timestamped {-age:.0f} s in the future")


def main() -> int:
    head("Real traffic, arriving the way real traffic arrives")
    # Sent as 1..8. Arrives shuffled, because hops 3 and 4 sat in a spool
    # waiting for a window while 5 and 6 took a shorter chain.
    arrival_order = [1, 2, 5, 6, 3, 4, 8, 7]
    print(f"  sent:     {list(range(1, 9))}")
    print(f"  arrived:  {arrival_order}")
    print()

    strict = StrictCounter()
    lost = 0
    for seq in arrival_order:
        try:
            strict.check("rover-01", seq)
        except ReplayDetected:
            lost += 1
    show("the strict counter throws away", f"{lost} of 8 genuine messages")

    guard = ReplayGuard(window=8)
    kept = 0
    for seq in arrival_order:
        try:
            guard.check_and_record("rover-01", seq)
            kept += 1
        except ReplayDetected:
            pass
    show("the sliding window keeps", f"{kept} of 8")
    print()
    print("  A security control that silently deletes good science is not a")
    print("  security control, it is an outage with a justification.")

    head("Now the attacker replays yesterday's drive command")
    guard2 = ReplayGuard(window=8)
    for seq in (40, 41, 42, 43):
        guard2.check_and_record("master-control", seq)
    show("the rover has seen", "seq 40, 41, 42, 43")

    for label, seq in (("immediate replay of 43", 43),
                       ("replay of 41, still in window", 41),
                       ("replay of last week's seq 12", 12),
                       ("a genuinely new 44", 44)):
        try:
            guard2.check_and_record("master-control", seq)
            show(label, "ACCEPTED")
        except ReplayDetected as exc:
            show(label, f"REFUSED - {exc}")

    head("The other clock: freshness")
    now = 1_767_225_600.0
    for label, sent in (("sent 4 minutes ago", now - 240),
                        ("sent 2 hours ago, long spool wait", now - 7200),
                        ("recorded last week, released now", now - 604800),
                        ("timestamped an hour in the future", now + 3600)):
        try:
            check_freshness(sent, now)
            show(label, "ACCEPTED")
        except StaleEnvelope as exc:
            show(label, f"REFUSED - {exc}")
    print()
    print("  Note the second row. Two hours old and still accepted, because")
    print("  on this mission that is *normal*: the envelope was sitting in a")
    print("  spool waiting for a relay. A freshness bound tuned for a web")
    print("  API would reject the mission's own routine traffic.")

    head("Why replay is checked LAST")
    print("  In marsnet/crypto.py the order is: addressed to us, known peer,")
    print("  fresh, signature valid, decrypts, and only then replay.")
    print()
    print("  Consider the alternative. Check replay first, and an attacker")
    print("  who cannot forge anything at all can still send garbage claiming")
    print("  to be 'rover-01, seq 999999'. The guard records it, the window")
    print("  slides forward, and every real message the rover sends for the")
    print("  next million sequence numbers is refused as old.")
    print()
    print("  A denial of service, mounted by someone who never had a key.")
    print("  Only a message that has already proved it is genuine gets to")
    print("  touch state that persists. That ordering is the whole defence,")
    print("  and it is four lines further down a function.")

    try_this("""
    1. Set the window to 2 and re-run the shuffled arrival. How much genuine
       traffic does a too-small window discard?
    2. What memory does ReplayGuard use if a rover sends a message every 30
       seconds for two years? Find the line that bounds it.
    3. Implement the message-id cache the real system also keeps: a set of
       recently seen `mid` values. What does it catch that the sequence
       window does not?
    4. Move the check_and_record call to the top of a copy of lesson 7's
       open_envelope, then mount the lockout attack described above. Watch
       a rover you cannot forge for get silenced anyway.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
