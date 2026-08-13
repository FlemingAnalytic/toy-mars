#!/usr/bin/env python3
"""Lesson 10 - A machine that has to be safe with nobody watching.

    python3 learn/lesson10_rover_state_machine.py

The rover is a state machine. It is in exactly one state, it accepts one
command at a time, and it takes real time to do anything. Drilling nine
inches is ten minutes of drilling; there is no version of the code where it
happens instantly, because there is no version of Mars where it does.

What makes it interesting is the light delay from lesson 5. By the time the
ground hears the answer, the rover has already acted on the question. So the
rover cannot ask. It has to be able to say no, on its own, correctly, with
the nearest human six minutes away and unable to intervene.

Python you will meet
    StrEnum, dataclass, a dispatch dict, guard clauses, returning a result
    object instead of raising, and a tick(dt) loop

Mars you will meet
    the science sequence, the mission envelope, defence in depth, energy
    admission control, and why the answer to a command is a document

The real thing
    marsnet/nodes/rover.py (accept, _reject_reason, tick, _complete)
    marsnet/messages.py    (Command, Ack, validate_command)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from toolkit import head, show, try_this

PROBE_MIN_DEPTH_IN = 6.0
PROBE_MAX_DEPTH_IN = 12.0
CAROUSEL_SLOTS = 4               # the real rover carries 12
DRILL_RATE_IN_S = 0.015          # about 11 minutes for a 10-inch core
DRIVE_SPEED_M_S = 0.042          # about 150 m/h, like Curiosity

BATTERY_WH = 900.0
BASE_LOAD_W = 9.0
ACTIVITY_W = {"driving": 130.0, "probing": 170.0, "sampling": 85.0,
              "lifting": 70.0, "analyzing": 75.0}
SOC_ACTIVITY_RESERVE = 45.0      # never plan work that would finish below this


class State(StrEnum):
    """StrEnum: a set of named values that are also strings.

    ``State.IDLE == "idle"`` is True, which means these serialise into JSON
    and log lines with no conversion, while still giving you a fixed
    vocabulary that a typo cannot join.
    """

    IDLE = "idle"
    DRIVING = "driving"
    PROBING = "probing"
    SAMPLING = "sampling"
    LIFTING = "lifting"
    ANALYZING = "analyzing"
    FAULTED = "faulted"
    SAFE = "safe"                # alive and talking, science suspended


class CommandType(StrEnum):
    MOVE = "move"
    PROBE_DOWN = "probe_down"
    SAMPLE = "sample"
    LIFT_SAMPLER = "lift_sampler"
    ANALYZE = "analyze"
    STORE = "store"
    HALT = "halt"


@dataclass
class Command:
    command_id: str
    type: CommandType
    issued_by: str               # the engineer's username, for the audit trail
    args: dict = field(default_factory=dict)


@dataclass
class Ack:
    """The rover's answer. Never just True or False.

    A boolean would tell the engineer that the command failed. This tells
    them *why*, which is the only useful thing when the next attempt costs
    another round trip. It is also what lands in the mission record.
    """

    command_id: str
    status: str                  # accepted | rejected | completed | failed
    detail: str


@dataclass
class Rover:
    node_id: str
    state: State = State.IDLE
    probe_depth_in: float = 0.0
    sampler_loaded: bool = False
    carousel: list[str] = field(default_factory=list)
    energy_wh: float = BATTERY_WH * 0.7
    faults: list[str] = field(default_factory=list)
    now: float = 0.0
    _active: Command | None = None
    _remaining_s: float = 0.0
    _samples: int = 0

    @property
    def battery_pct(self) -> float:
        return 100.0 * self.energy_wh / BATTERY_WH

    @property
    def busy(self) -> bool:
        return self._active is not None

    # --- deciding whether to do it ------------------------------------------

    def accept(self, cmd: Command) -> Ack:
        """The front door. Refuse, or start."""
        reason = self._reject_reason(cmd)
        if reason:
            return Ack(cmd.command_id, "rejected", reason)

        if cmd.type is CommandType.HALT:
            # HALT is also the ground's clear-fault action - the only command
            # a faulted rover accepts. If it did not clear latched faults,
            # nothing ever would and the rover would carry a stale fault for
            # the rest of the mission.
            self._active, self._remaining_s = None, 0.0
            self.state = State.IDLE
            cleared, self.faults = self.faults, []
            detail = "halted" + (f", cleared {', '.join(cleared)}" if cleared else "")
            return Ack(cmd.command_id, "completed", detail)

        self._active = cmd
        self._remaining_s = self._duration_s(cmd)
        self.state = {
            CommandType.MOVE: State.DRIVING,
            CommandType.PROBE_DOWN: State.PROBING,
            CommandType.SAMPLE: State.SAMPLING,
            CommandType.LIFT_SAMPLER: State.LIFTING,
            CommandType.ANALYZE: State.ANALYZING,
            CommandType.STORE: State.IDLE,
        }[cmd.type]
        return Ack(cmd.command_id, "accepted",
                   f"executing, eta {self._remaining_s:.0f}s")

    def _reject_reason(self, cmd: Command) -> str | None:
        """Every way this command could be a bad idea, in priority order.

        A wall of guard clauses is exactly right here. Each one is a
        separate mission rule, each returns a sentence an engineer can act
        on, and reading top to bottom tells you what the rover cares about
        and in what order.
        """
        if self.state is State.FAULTED and cmd.type is not CommandType.HALT:
            return f"rover is faulted: {', '.join(self.faults)}"
        if self.busy and cmd.type is not CommandType.HALT:
            return (f"busy executing {self._active.type} "
                    f"({self._remaining_s:.0f}s left)")
        if self.state is State.SAFE and cmd.type is not CommandType.HALT:
            return f"safe mode at {self.battery_pct:.0f}% - science suspended"

        # Energy admission control. Refuse work that would strand the rover
        # below its reserve, rather than half-doing it and abandoning it.
        # Deliberately pessimistic: it assumes zero solar input throughout,
        # so a drive approved at dawn finishes with margin to spare.
        need = self._energy_cost_wh(cmd)
        if need > 0.0:
            ending_at = self.battery_pct - 100.0 * need / BATTERY_WH
            if ending_at < SOC_ACTIVITY_RESERVE:
                return (f"insufficient energy: {cmd.type} needs {need:.0f} Wh, "
                        f"would finish at {ending_at:.0f}% "
                        f"(reserve {SOC_ACTIVITY_RESERVE:.0f}%)")

        # Now the physical rules, one per command type.
        if cmd.type is CommandType.MOVE:
            if self.probe_depth_in > 0.0:
                return "cannot drive with the probe in the ground - lift it first"
        elif cmd.type is CommandType.PROBE_DOWN:
            depth = float(cmd.args.get("depth_in", 0.0))
            if not PROBE_MIN_DEPTH_IN <= depth <= PROBE_MAX_DEPTH_IN:
                return (f'depth {depth}" outside the {PROBE_MIN_DEPTH_IN:.0f}-'
                        f'{PROBE_MAX_DEPTH_IN:.0f}" mission envelope')
            if self.probe_depth_in > 0.0:
                return "probe already in the ground"
        elif cmd.type is CommandType.SAMPLE:
            if self.probe_depth_in <= 0.0:
                return "probe is not in the ground - issue probe_down first"
            if self.sampler_loaded:
                return "sampler already holds an uncleared core"
        elif cmd.type is CommandType.LIFT_SAMPLER:
            if self.probe_depth_in <= 0.0:
                return "probe is already retracted"
        elif cmd.type is CommandType.ANALYZE:
            if not self.sampler_loaded:
                return "no core in the sampler to analyze"
        elif cmd.type is CommandType.STORE:
            if not self.sampler_loaded:
                return "no core in the sampler to store"
            if len(self.carousel) >= CAROUSEL_SLOTS:
                return f"carousel full ({CAROUSEL_SLOTS} slots) - discard one first"
        return None

    # --- how long, and how much -----------------------------------------------

    def _duration_s(self, cmd: Command) -> float:
        if cmd.type is CommandType.MOVE:
            return float(cmd.args["distance_m"]) / DRIVE_SPEED_M_S
        if cmd.type is CommandType.PROBE_DOWN:
            return float(cmd.args["depth_in"]) / DRILL_RATE_IN_S
        if cmd.type is CommandType.SAMPLE:
            return 240.0
        if cmd.type is CommandType.LIFT_SAMPLER:
            return 180.0
        if cmd.type is CommandType.ANALYZE:
            return 600.0            # spectrometer integration time
        return 60.0

    def _energy_cost_wh(self, cmd: Command) -> float:
        state = {CommandType.MOVE: "driving",
                 CommandType.PROBE_DOWN: "probing",
                 CommandType.SAMPLE: "sampling",
                 CommandType.LIFT_SAMPLER: "lifting",
                 CommandType.ANALYZE: "analyzing"}.get(cmd.type)
        if state is None:
            return 0.0
        return (ACTIVITY_W[state] + BASE_LOAD_W) * self._duration_s(cmd) / 3600.0

    # --- doing it -------------------------------------------------------------

    def tick(self, dt: float) -> list[Ack]:
        """Advance ``dt`` seconds. Returns anything worth telling Earth.

        Note what this does NOT do: wait for permission. If the link drops
        mid-drill, drilling continues. Autonomy under blackout is not a
        feature bolted on, it is the consequence of the rover only ever
        being told things minutes after they were decided.
        """
        self.now += dt
        out: list[Ack] = []
        if self._active is not None:
            self._remaining_s -= dt
            if self._remaining_s <= 0.0:
                cmd, self._active = self._active, None
                self._remaining_s = 0.0
                self.energy_wh = max(0.0, self.energy_wh - self._energy_cost_wh(cmd))
                out.append(self._complete(cmd))
        return out

    def _complete(self, cmd: Command) -> Ack:
        # A dispatch dict instead of a chain of ifs: each verb's effect in
        # one place, and adding a verb is one line rather than a new branch.
        detail = {
            CommandType.MOVE: self._do_move,
            CommandType.PROBE_DOWN: self._do_probe,
            CommandType.SAMPLE: self._do_sample,
            CommandType.LIFT_SAMPLER: self._do_lift,
            CommandType.ANALYZE: self._do_analyze,
            CommandType.STORE: self._do_store,
        }[cmd.type](cmd)
        self.state = State.IDLE
        return Ack(cmd.command_id, "completed", detail)

    def _do_move(self, cmd: Command) -> str:
        return f"drove {cmd.args['distance_m']:.0f} m on {cmd.args['bearing_deg']:.0f}"

    def _do_probe(self, cmd: Command) -> str:
        self.probe_depth_in = float(cmd.args["depth_in"])
        return f'probe at {self.probe_depth_in:.1f}"'

    def _do_sample(self, cmd: Command) -> str:
        self._samples += 1
        self.sampler_loaded = True
        return f"core s-{self._samples:04d} in the sampler"

    def _do_lift(self, cmd: Command) -> str:
        self.probe_depth_in = 0.0
        return "probe retracted"

    def _do_analyze(self, cmd: Command) -> str:
        # Lesson 12 runs the real spectrometer model. Here it is a number.
        return f"s-{self._samples:04d}: 1,204 ppb marzite - POSITIVE"

    def _do_store(self, cmd: Command) -> str:
        self.carousel.append(f"s-{self._samples:04d}")
        self.sampler_loaded = False
        return f"stored in slot {len(self.carousel)}/{CAROUSEL_SLOTS}"


def run(rover: Rover, cmd: Command, *, quiet: bool = False) -> None:
    """Send a command and let time pass until the rover finishes it."""
    ack = rover.accept(cmd)
    mark = {"accepted": "->", "completed": "->", "rejected": "XX"}[ack.status]
    if not quiet or ack.status == "rejected":
        show(f"{mark} {cmd.type}", f"{ack.status.upper()}: {ack.detail}")
    while rover.busy:
        for done in rover.tick(60.0):
            show("   ...", f"{done.status.upper()}: {done.detail}")


def main() -> int:
    head("The science sequence, in the only order that works")
    rover = Rover("rover-01")
    sequence = [
        Command("c-01", CommandType.MOVE, "k.varga",
                {"bearing_deg": 90.0, "distance_m": 40.0}),
        Command("c-02", CommandType.PROBE_DOWN, "k.varga", {"depth_in": 9.5}),
        Command("c-03", CommandType.SAMPLE, "k.varga"),
        Command("c-04", CommandType.LIFT_SAMPLER, "k.varga"),
        Command("c-05", CommandType.ANALYZE, "k.varga"),
        Command("c-06", CommandType.STORE, "k.varga"),
    ]
    for cmd in sequence:
        run(rover, cmd)
    show("battery after one core", f"{rover.battery_pct:.1f}%")
    show("elapsed", f"{rover.now / 60:.0f} minutes")

    head("Every way to get it wrong")
    r = Rover("rover-02")
    attempts = [
        ("drill 24 inches", Command("x-1", CommandType.PROBE_DOWN, "k.varga",
                                    {"depth_in": 24.0})),
        ("drill 2 inches", Command("x-2", CommandType.PROBE_DOWN, "k.varga",
                                   {"depth_in": 2.0})),
        ("sample with no hole", Command("x-3", CommandType.SAMPLE, "k.varga")),
        ("analyze an empty sampler", Command("x-4", CommandType.ANALYZE, "k.varga")),
        ("drive 400 m on 70% battery",
         Command("x-5", CommandType.MOVE, "k.varga",
                 {"bearing_deg": 45.0, "distance_m": 400.0})),
    ]
    for label, cmd in attempts:
        ack = r.accept(cmd)
        show(label, f"{ack.status.upper()}: {ack.detail}")
    print()
    print("  Not one of those needed a human. Each refusal is a sentence the")
    print("  engineer can act on, and it arrives one round trip later")
    print("  instead of being discovered as a silent no-op.")

    head("You cannot drive with the drill in the ground")
    r2 = Rover("rover-03")
    run(r2, Command("y-1", CommandType.PROBE_DOWN, "k.varga", {"depth_in": 8.0}))
    run(r2, Command("y-2", CommandType.MOVE, "k.varga",
                    {"bearing_deg": 0.0, "distance_m": 20.0}))
    print()
    print("  That rule is not in the API. It is here, on the rover, because")
    print("  the API is on Earth and could be compromised. A command that")
    print("  got through a hostile ground segment still cannot break the")
    print("  drill. Defence in depth means the same rule checked twice, in")
    print("  two places, by two systems that fail differently.")

    head("The rover is busy and does not care who is asking")
    r3 = Rover("rover-04")
    ack = r3.accept(Command("z-1", CommandType.PROBE_DOWN, "k.varga",
                            {"depth_in": 11.0}))
    show("start an 11-inch core", f"{ack.status.upper()}: {ack.detail}")
    r3.tick(120.0)
    ack = r3.accept(Command("z-2", CommandType.MOVE, "director.chen",
                            {"bearing_deg": 10.0, "distance_m": 5.0}))
    show("mission director says drive", f"{ack.status.upper()}: {ack.detail}")
    ack = r3.accept(Command("z-3", CommandType.HALT, "director.chen"))
    show("mission director says HALT", f"{ack.status.upper()}: {ack.detail}")
    print()
    print("  Rank does not enter into it. The rover has one arm and one")
    print("  drill, and the only command that interrupts work is the one")
    print("  that stops it. Authority is settled on Earth, in lesson 11 -")
    print("  by the time a command reaches Mars it is already legitimate,")
    print("  and all that is left is whether it is *possible*.")

    try_this("""
    1. Fill the carousel, then try to store a fifth core. Then work out
       what a real mission does when it is full and still finding marzite.
    2. Set the battery to 50% and try the 400 m drive again. Find the
       longest drive that is accepted. Does it match your arithmetic?
    3. Add a `discard` command that empties the sampler without storing it,
       and a rule that stops you discarding a positive assay.
    4. Make tick() fault the rover partway through a drill - append to
       self.faults and set State.FAULTED. Check that HALT is the only thing
       that clears it, and that everything else is refused meanwhile.
    5. Read _reject_reason in marsnet/nodes/rover.py and find the two checks
       this toy leaves out. Both are about states this lesson does not have.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
