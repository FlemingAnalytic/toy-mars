#!/usr/bin/env python3
"""Lesson 6 - When there is no route at all.

    python3 learn/lesson06_store_and_forward.py

Lesson 4 could fail. Sometimes there is genuinely no chain of spacecraft
between a rover and Earth, and no amount of searching invents one.

The internet's answer to that is to give up: TCP times out and the connection
dies. That answer is useless here, because "no route" is the normal condition
for hours at a stretch. This mission's answer is to *keep the data and wait*.
That single choice is the difference between a high-latency network and a
disruption-tolerant one.

Python you will meet
    heapq, dataclass(order=True), field(compare=False), tuple ordering,
    a class that owns mutable state, and the __len__ dunder method

Mars you will meet
    the outbound spool, priority ordering, time-to-live, capacity shedding,
    and why an alert overtakes a week of telemetry

The real thing
    marsnet/routing.py (StoreAndForward)
    marsnet/messages.py (PRIORITY)
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field

from toolkit import head, show, try_this

#: Lower number wins. These are the real values from marsnet/messages.py.
#: The ordering is a mission statement in six lines: a rover in trouble is
#: heard before a rover reporting that it is fine.
PRIORITY = {
    "alert": 0,       # something is wrong
    "command": 1,     # the ground wants something done
    "ack": 2,         # did the last command take?
    "science": 4,     # the reason the mission exists
    "telemetry": 6,   # routine health
    "heartbeat": 8,   # I am still here
}


@dataclass
class Message:
    """A stand-in for the sealed envelope of lesson 7."""

    kind: str
    body: str

    @property
    def priority(self) -> int:
        return PRIORITY.get(self.kind, 5)


@dataclass(order=True)
class _Queued:
    """One message waiting its turn.

    ``order=True`` makes dataclass write the comparison methods, which is
    what lets heapq order these. The field order *is* the sort order:
    priority first, then how long it has waited, then a counter.

    ``field(compare=False)`` on the message itself matters. Without it,
    Python would try to compare two Message objects when the first three
    fields tie - and Message has no ordering, so it would raise TypeError
    at some random moment in the mission. The counter exists to make sure
    that tie never happens in the first place.
    """

    priority: int
    enqueued_at: float
    counter: int
    msg: Message = field(compare=False)


class StoreAndForward:
    """A node's outbound spool: what it is holding until a window opens."""

    def __init__(self, node_id: str, *, ttl_s: float = 7200.0,
                 capacity: int = 8) -> None:
        self.node_id = node_id
        self.ttl_s = ttl_s
        self.capacity = capacity
        self._heap: list[_Queued] = []
        self._counter = 0
        self.dropped_expired = 0
        self.dropped_full = 0

    def __len__(self) -> int:
        """Defining __len__ makes len(spool) work, and also `if spool:`."""
        return len(self._heap)

    def enqueue(self, msg: Message, now: float) -> None:
        if len(self._heap) >= self.capacity:
            # Full. Something has to go, and the choice is a policy decision:
            # shed the *lowest priority, oldest* item, never the newest.
            # Fresh telemetry is worth more than stale telemetry, and dropping
            # the arrival would mean the spool got worse the busier it got.
            victim = max(self._heap)
            self._heap.remove(victim)
            heapq.heapify(self._heap)     # removal broke the heap; rebuild it
            self.dropped_full += 1
        self._counter += 1
        heapq.heappush(self._heap, _Queued(msg.priority, now, self._counter, msg))

    def expire(self, now: float) -> int:
        """Drop anything past its time-to-live. Returns how many went.

        Data that is too old to be useful is worse than no data: it occupies
        a contact window that fresher data needed.
        """
        keep = [q for q in self._heap if now - q.enqueued_at <= self.ttl_s]
        dropped = len(self._heap) - len(keep)
        if dropped:
            self.dropped_expired += dropped
            self._heap = keep
            heapq.heapify(self._heap)
        return dropped

    def drain(self, limit: int | None = None) -> list[Message]:
        """Pop up to ``limit`` messages, best first.

        ``limit`` is the contact window: how many you can actually push
        through before the relay sets. Everything else stays spooled.
        """
        out: list[Message] = []
        while self._heap and (limit is None or len(out) < limit):
            out.append(heapq.heappop(self._heap).msg)
        return out


def main() -> int:
    head("A rover works through a blackout")
    spool = StoreAndForward("rover-01", capacity=8)
    t = 0.0
    script = [
        ("telemetry", "soc 78%, idle"),
        ("science", "sample-0007 assay: 41 ppb"),
        ("telemetry", "soc 74%, drilling"),
        ("science", "sample-0008 assay: 1,204 ppb MARZITE"),
        ("heartbeat", "alive"),
        ("alert", "DRILL_STALL at 7.2 inches"),
        ("telemetry", "soc 71%, faulted"),
        ("ack", "cmd-4471 REJECTED: rover is faulted"),
    ]
    for kind, body in script:
        t += 300.0
        spool.enqueue(Message(kind, body), t)
        show(f"T+{t / 60:5.0f} min", f"spooled {kind:<10} (holding {len(spool)})")
    print()
    print("  Eight messages, no route the whole time, nothing lost. The")
    print("  rover kept drilling and kept recording. This is the part that")
    print("  makes the network disruption *tolerant* rather than just slow.")

    head("A short contact window opens - room for three")
    for msg in spool.drain(limit=3):
        show(msg.kind.upper(), msg.body)
    print()
    print("  The drill stall goes first, then the ack saying a command was")
    print("  refused, then the older of the two science results. Not one")
    print("  telemetry frame made it, and that is correct: the ground needs")
    print("  to know the drill jammed far more than it needs another")
    print("  state-of-charge reading. The heap did that ordering; nobody")
    print("  called sort().")
    show("still holding", f"{len(spool)} messages")

    head("The window closes again, and a lot more piles up")
    for i in range(6):
        t += 300.0
        spool.enqueue(Message("telemetry", f"soc {70 - i}%"), t)
    show("capacity", spool.capacity)
    show("holding", len(spool))
    show("shed because the spool was full", spool.dropped_full)
    print()
    print("  The spool is finite, so at some point the choice stops being")
    print("  'what do I send' and becomes 'what do I throw away'. Making")
    print("  that choice explicitly, in one place, beats discovering it as a")
    print("  memory error on another planet.")

    head("And some of it simply gets too old to matter")
    show("time-to-live", f"{spool.ttl_s / 3600:.0f} h")
    dropped = spool.expire(t + 3.0 * 3600.0)
    show("expired three hours later", dropped)
    show("left", len(spool))

    try_this("""
    1. Give the marzite science message priority 0, above the alert. Re-run
       and watch what the first contact window carries instead. Is that the
       mission you want?
    2. Delete `field(compare=False)` from _Queued.msg and force a tie by
       enqueueing two messages with the same priority and the same time.
       Read the TypeError carefully - it is a good one.
    3. Change the shedding rule to drop the *newest* item instead of
       max(self._heap). Then argue for whichever you prefer.
    4. Add a `requeue` method for a message whose transmission failed. Does
       it go back with its original timestamp or a new one? Both answers are
       defensible; work out what each does to fairness.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
