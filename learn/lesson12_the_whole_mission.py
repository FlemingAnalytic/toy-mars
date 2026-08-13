#!/usr/bin/env python3
"""Lesson 12 - All of it at once.

    python3 learn/lesson12_the_whole_mission.py

Eleven lessons, eleven pieces. This one bolts them together and runs a
mission: an engineer signs in, is checked against a permission matrix, issues
a command, and the command is sealed, routed across a constellation that is
moving the whole time, delivered at the real speed of light, validated by a
rover that is entitled to refuse it, executed over ten minutes of drilling,
and answered by science that takes another light-time to come home.

Along the way a hostile ground station tampers with one envelope, and you get
to watch it be refused and named.

Nothing new is introduced here. Every import at the top is a lesson you have
already read, which is the point: the mission is not one clever thing, it is
nine ordinary things that have to agree with each other.

Python you will meet
    importing your own modules, composing objects you did not write, a
    discrete-event loop, heapq as a schedule, and reading a simulation's
    output as evidence rather than as decoration

The real thing
    marsnet/network.py (MarsNetwork.step - the same tick order, in earnest)
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field

from toolkit import head, show, try_this

# Lesson 4: geometry, the visibility graph, and the route search.
from lesson04_finding_a_route import (GROUND_IDS, Unroutable, find_path,
                                      links_at, range_km)
# Lesson 6: the priority spool.
from lesson06_store_and_forward import PRIORITY
# Lesson 7: sealed envelopes.
from lesson07_sealing_a_message import CryptoError, Envelope, open_envelope, seal
# Lesson 8: replay defence.
from lesson08_replay_and_freshness import ReplayDetected, ReplayGuard
# Lesson 10: the rover state machine.
from lesson10_rover_state_machine import Command, CommandType, Rover
# Lesson 11: who is allowed to ask for this.
from lesson11_who_may_do_what import (Forbidden, Permission, Principal, Role)

SPEED_OF_LIGHT_KM_S = 299792.458
MASTER = "master-control"
FIBRE_DELAY_S = 0.05             # receive site to master control, over fibre

#: Everybody whose key the mission holds. An id absent from this set is not
#: unverified, it is refused - lesson 7.
FLEET = {"rover-01", "rover-03", "rover-04",
         "mod-alpha", "mod-bravo", "mod-charlie",
         "gs-goldstone", "gs-madrid", "gs-canberra", MASTER}


# ---- one node's outbound spool (lesson 6, holding envelopes) ---------------


class Spool:
    def __init__(self) -> None:
        self._heap: list[tuple[int, float, int, Envelope]] = []
        self._n = 0

    def __len__(self) -> int:
        return len(self._heap)

    def enqueue(self, env: Envelope, now: float) -> None:
        self._n += 1
        heapq.heappush(self._heap,
                       (PRIORITY.get(env.hdr["kind"], 5), now, self._n, env))

    def drain(self) -> list[Envelope]:
        out = []
        while self._heap:
            out.append(heapq.heappop(self._heap)[3])
        return out


# ---- forwarding policy (lesson 4, one hop at a time) ------------------------


def next_hop(pos, links, at_node: str, dst: str) -> str | None:
    """One hop closer to ``dst``, or None meaning 'hold and try again'.

    Only the destination is consulted - never a payload. A relay routes on
    the authenticated header alone, because the payload is a box it has no
    key for.
    """
    if dst == MASTER:
        if at_node in GROUND_IDS:
            return MASTER                      # terrestrial fibre, last hop
        try:
            return find_path(pos, links, at_node, set(GROUND_IDS))[1]
        except Unroutable:
            return None

    if at_node == MASTER:
        # Uplink: pick the receive site with the shortest chain to the rover.
        best: tuple[int, str] | None = None
        for gid in sorted(GROUND_IDS):
            try:
                path = find_path(pos, links, gid, {dst})
            except Unroutable:
                continue
            if best is None or len(path) < best[0]:
                best = (len(path), gid)
        return best[1] if best else None

    try:
        return find_path(pos, links, at_node, {dst})[1]
    except Unroutable:
        return None


# ---- the mission ------------------------------------------------------------


@dataclass
class InFlight:
    arrive_at: float
    seq: int
    to_node: str
    env: Envelope = field(compare=False)

    def __lt__(self, other: "InFlight") -> bool:
        return (self.arrive_at, self.seq) < (other.arrive_at, other.seq)


class Mission:
    """Six nodes, one rover doing science, and a log of everything."""

    def __init__(self, rover_id: str = "rover-01") -> None:
        self.t = 0.0
        self.rover_id = rover_id
        self.rover = Rover(rover_id)
        self.spools: dict[str, Spool] = {n: Spool() for n in FLEET}
        self.flight: list[InFlight] = []
        self.seq_out: dict[str, int] = {n: 0 for n in FLEET}
        self.guards: dict[str, ReplayGuard] = {n: ReplayGuard(64) for n in FLEET}
        self.events: list[tuple[float, str, str]] = []
        self.security: list[dict] = []
        self.science: list[dict] = []
        self.interceptor = None          # set to tamper with traffic in flight
        self._flight_seq = 0
        #: The science sequence from lesson 10. Master control sends the next
        #: one only when the previous has been confirmed complete - which
        #: costs a full round trip each time. This is what makes a single
        #: core an afternoon's work rather than a minute's.
        self.plan: list[tuple[str, dict]] = []
        self.plan_i = 0
        self.issued_by = "system"

    # --- logging ------------------------------------------------------------

    def log(self, who: str, what: str) -> None:
        self.events.append((self.t, who, what))

    # --- sending ------------------------------------------------------------

    def issue_next(self) -> None:
        """Send the next command in the plan, if there is one."""
        if self.plan_i >= len(self.plan):
            return
        verb, args = self.plan[self.plan_i]
        self.plan_i += 1
        self.emit(MASTER, self.rover_id, "command",
                  {"command_id": f"cmd-{self.plan_i:04d}", "type": verb,
                   "issued_by": self.issued_by, "args": args})
        self.log(MASTER, f"issued {verb} as cmd-{self.plan_i:04d}")

    def emit(self, src: str, dst: str, kind: str, payload: dict) -> None:
        """Seal something and put it on the sending node's spool."""
        self.seq_out[src] += 1
        env = seal(src, dst, kind, self.seq_out[src], self.t, payload)
        self.spools[src].enqueue(env, self.t)

    def launch(self, src: str, to_node: str, env: Envelope) -> None:
        """Put an envelope in flight, one light-time from arriving."""
        if self.interceptor is not None:
            env = self.interceptor(env, src, to_node) or env

        if MASTER in (src, to_node):
            delay = FIBRE_DELAY_S
        else:
            pos, _ = links_at(self.t)
            delay = range_km(pos, src, to_node) / SPEED_OF_LIGHT_KM_S

        self._flight_seq += 1
        heapq.heappush(self.flight,
                       InFlight(self.t + delay, self._flight_seq, to_node, env))
        if delay > 60.0:
            self.log(src, f"{env.hdr['kind']} away to {to_node}, "
                          f"arrives in {delay / 60:.1f} min")

    # --- receiving ----------------------------------------------------------

    def deliver(self, node: str, env: Envelope) -> None:
        env.trace.append(node)
        if node != env.hdr["dst"]:
            # A relay. It cannot read this and does not try; it re-spools it
            # and forwards it when the geometry offers a next hop.
            self.spools[node].enqueue(env, self.t)
            return

        try:
            payload = open_envelope(env, node, FLEET)
            self.guards[node].check_and_record(env.hdr["src"], env.hdr["seq"])
        except (CryptoError, ReplayDetected) as exc:
            self.security.append({"at": self.t, "at_node": node,
                                  "src": env.hdr.get("src"),
                                  "reason": type(exc).__name__,
                                  "last_hop": env.trace[-2] if len(env.trace) > 1
                                              else None})
            self.log(node, f"REFUSED {type(exc).__name__} from "
                           f"{env.hdr.get('src')}")
            return

        self.receive(node, env.hdr["kind"], payload, env.hdr["src"])

    def receive(self, node: str, kind: str, payload: dict, src: str) -> None:
        if node == self.rover_id and kind == "command":
            cmd = Command(payload["command_id"], CommandType(payload["type"]),
                          payload["issued_by"], payload.get("args", {}))
            ack = self.rover.accept(cmd)
            self.log(node, f"{cmd.type} -> {ack.status.upper()}: {ack.detail}")
            self.emit(node, MASTER, "ack",
                      {"command_id": ack.command_id, "status": ack.status,
                       "detail": ack.detail})
        elif node == MASTER and kind == "ack":
            self.log(MASTER, f"ack for {payload['command_id']}: "
                             f"{payload['status'].upper()} - {payload['detail']}")
            # The next step only goes out once the last one is confirmed
            # done. A ground that fired the whole sequence at once would be
            # guessing about a machine it cannot see.
            if payload["status"] == "completed":
                self.issue_next()
        elif node == MASTER and kind == "science":
            self.science.append(payload)
            self.log(MASTER, f"science: {payload['sample_id']} "
                             f"{payload['marzite_ppb']:.0f} ppb")

    # --- the tick -----------------------------------------------------------

    def step(self, dt: float) -> None:
        """One tick. The order of these five calls is itself a design.

        Rovers act first (they are autonomous and do not wait for us),
        then arrivals are delivered, then every spool gets a chance to
        forward. Do it in the other order and a message can appear to
        cross two hops in one tick, which would quietly understate the
        latency the whole mission is built around.
        """
        self.t += dt

        for ack in self.rover.tick(dt):
            self.log(self.rover_id, f"{ack.status.upper()}: {ack.detail}")
            self.emit(self.rover_id, MASTER, "ack",
                      {"command_id": ack.command_id, "status": ack.status,
                       "detail": ack.detail})
            if "ppb" in ack.detail:
                self.emit(self.rover_id, MASTER, "science",
                          {"sample_id": ack.detail.split(":")[0],
                           "marzite_ppb": 1204.5, "depth_in": 9.5,
                           "rover_id": self.rover_id})

        while self.flight and self.flight[0].arrive_at <= self.t:
            item = heapq.heappop(self.flight)
            self.deliver(item.to_node, item.env)

        pos, links = links_at(self.t)
        for node in sorted(self.spools):
            for env in self.spools[node].drain():
                hop = next_hop(pos, links, node, env.hdr["dst"])
                if hop is None:
                    self.spools[node].enqueue(env, self.t)   # no window - hold
                else:
                    self.launch(node, hop, env)


def main() -> int:
    head("1. An engineer signs in and asks for a nine-inch core")
    engineer = Principal("k.varga", Role.ENGINEER)
    try:
        engineer.require(Permission.SEND_COMMAND)
        show("k.varga (engineer) may cmd:send", "yes - request accepted")
    except Forbidden as exc:
        show("refused", exc)

    viewer = Principal("v.reyes", Role.VIEWER)
    try:
        viewer.require(Permission.SEND_COMMAND)
    except Forbidden as exc:
        show("v.reyes (viewer) tries the same", f"403 - {exc}")
    print()
    print("  That check happened on Earth, before anything was sealed. A")
    print("  request that fails it never becomes an envelope and never")
    print("  spends a byte of downlink.")

    #: The whole science sequence from lesson 10: drill, take the core, pull
    #: the probe out, run the spectrometer, put the core in the carousel.
    PLAN = [("probe_down", {"depth_in": 9.5}),
            ("sample", {}),
            ("lift_sampler", {}),
            ("analyze", {}),
            ("store", {})]

    mission = Mission("rover-01")
    mission.plan = PLAN
    mission.issued_by = engineer.username
    mission.issue_next()

    head("2. The mission runs for six hours")
    for _ in range(720):                        # 720 ticks of 30 s
        mission.step(30.0)

    for at, who, what in mission.events:
        show(f"T+{at / 60:6.1f} min  {who}", what)

    head("3. What master control knows at the end")
    show("science records received", len(mission.science))
    for record in mission.science:
        show(f"  {record['sample_id']}",
             f"{record['marzite_ppb']:.0f} ppb at {record['depth_in']}\" "
             f"from {record['rover_id']}")
    show("rover state", mission.rover.state)
    show("rover battery", f"{mission.rover.battery_pct:.1f}%")
    print()
    show("wall time for one core",
         f"{mission.events[-1][0] / 60:.0f} minutes")
    print()
    print("  Read the timeline again and find the gaps. The command left at")
    print("  T+0 and the rover had never heard of it until T+14. The")
    print("  engineer did not know it had been accepted until T+27. The")
    print("  drilling itself took eleven minutes; the round trips took over")
    print("  two hours. Nothing was broken during any of that - this is what")
    print("  a working mission looks like.")

    head("4. Now a hostile receive site edits the science in flight")
    hostile = Mission("rover-01")

    def tamper(env: Envelope, src: str, dst: str) -> Envelope:
        """Flip one bit of any science leaving gs-madrid.

        The attacker cannot read the payload - it is sealed to master
        control - so this is vandalism rather than forgery. It is still the
        attack that matters: a mission that cannot tell altered science from
        real science has no science.
        """
        if src in GROUND_IDS and env.hdr["kind"] == "science":
            import base64
            raw = bytearray(base64.b64decode(env.ct))
            raw[0] ^= 0x01
            env.ct = base64.b64encode(bytes(raw)).decode()
        return env

    hostile.interceptor = tamper
    hostile.plan = PLAN
    hostile.issued_by = engineer.username
    hostile.issue_next()
    for _ in range(720):
        hostile.step(30.0)

    show("science accepted into the record", len(hostile.science))
    show("envelopes refused", len(hostile.security))
    for row in hostile.security:
        show(f"  refused at {row['at_node']}",
             f"{row['reason']} from {row['src']}, last hop {row['last_hop']}")
    print()
    print("  Zero altered records entered the mission database, and the log")
    print("  names the leg the bad envelope arrived through. Nobody had to")
    print("  detect an attack: the signature check is the same check that")
    print("  runs on every envelope, every time, and it simply failed.")
    print()
    print("  Note what the mission did NOT do: trust the trace. The trace is")
    print("  attacker-writable. What is trustworthy is that master control")
    print("  saw a signature fail on an envelope that came in over that leg,")
    print("  and enough of those clustering is evidence.")

    try_this("""
    1. Change the tamper hook to drop science envelopes entirely instead of
       corrupting them. Nothing is refused, because nothing arrives. Which
       log tells you? This is why a mission tracks what it *expected*.
    2. Make the interceptor replay a valid ack ten times. Watch lesson 8's
       guard refuse nine of them and find where in deliver() that happens.
    3. Issue a probe_down of 24 inches from a superadmin. Two independent
       systems refuse it. Find both.
    4. Run the mission at a time when rover-01 has no route to Earth (use
       lesson 4 to find one). Check that the science is spooled and arrives
       later rather than being lost.
    5. Open marsnet/network.py and read MarsNetwork.step(). It is the same
       five phases in the same order as Mission.step above, against six
       rovers, five relays, a real database and a real API. You now know
       what every line of it is for.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
