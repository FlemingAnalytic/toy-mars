#!/usr/bin/env python3
"""Lesson 5 - Six minutes of silence.

    python3 learn/lesson05_light_takes_time.py

Everything so far has been about whether a message *can* get through. This
lesson is about the fact that it takes minutes to do it, and what that does
to the job of operating a rover.

You do not drive a Mars rover. You write down what it should do, you send it,
and some minutes later you find out what it thought of the idea. By then it
has already done it, or already refused. There is no steering.

Python you will meet
    divmod, formatting numbers for humans, simulating time as a plain float,
    building a timeline as a list of (time, text) tuples and sorting it

Mars you will meet
    light delay, round-trip time, opposition and conjunction, and why every
    operational habit on this mission follows from one number

The real thing
    marsnet/orbit.py   (light_delay_s)
    marsnet/network.py (_launch - the hop that arrives one light-time later)
"""

from __future__ import annotations

import math

from toolkit import head, show, try_this

SPEED_OF_LIGHT_KM_S = 299792.458

#: Mars and Earth are not at a fixed distance. Both orbit the Sun at different
#: rates, so the gap between them breathes between these two extremes over
#: about 780 days - one *synodic period*.
MARS_EARTH_MIN_KM = 5.46e7       # opposition: Earth and Mars on the same side
MARS_EARTH_MAX_KM = 4.01e8       # conjunction: opposite sides, Sun in between
SYNODIC_S = 6.74e7               # 780 days


def light_delay_s(distance_km: float) -> float:
    """The one number this whole lesson is about."""
    return distance_km / SPEED_OF_LIGHT_KM_S


def mars_earth_km(t: float) -> float:
    """Distance between the planets at mission time ``t``.

    A cosine between the two extremes. The real geometry is two ellipses
    around the Sun; this reproduces the thing operations actually cares
    about, which is that the delay is not a constant you can hard-code.
    """
    phase = 2.0 * math.pi * (t % SYNODIC_S) / SYNODIC_S
    return MARS_EARTH_MIN_KM + 0.5 * (MARS_EARTH_MAX_KM - MARS_EARTH_MIN_KM) * (
        1.0 - math.cos(phase)
    )


def hms(seconds: float) -> str:
    """Seconds -> "1h 04m 12s". ``divmod`` returns quotient and remainder."""
    minutes, secs = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    return f"{minutes}m {secs:02d}s"


def main() -> int:
    head("The same message, at four points in the planets' dance")
    for label, day in (("opposition (closest)", 0),
                       ("three months later", 90),
                       ("six months later", 195),
                       ("conjunction (farthest)", 390)):
        t = day * 86400.0
        km = mars_earth_km(t)
        one_way = light_delay_s(km)
        show(label, f"{km / 1e6:6.1f} M km   one way {hms(one_way)}   "
                    f"round trip {hms(2 * one_way)}")
    print()
    print("  Nothing in that table is a delay you can engineer away. It is")
    print("  the distance divided by the speed of light. The only thing you")
    print("  can change is how you work.")

    head("What actually happens when an engineer sends a command")
    # A mid-range mission day: about 3 minutes each way, the figure quoted in
    # the mission brief.
    one_way = 3.0 * 60.0
    drill_s = 8.0 / 0.015          # 8 inches at the real drill rate

    timeline = [
        (0.0, "engineer at the console presses SEND"),
        (0.0, "the API validates the depth and seals the envelope"),
        (1.0, "the envelope reaches an Earth receive site"),
        (one_way, "the rover receives it, checks the signature, accepts it"),
        (one_way + 1.0, "the rover starts drilling - nobody on Earth knows yet"),
        (one_way + 2.0, "the ACCEPTED ack starts its journey home"),
        (2 * one_way + 2.0, "the console finally shows: ACCEPTED"),
        (one_way + drill_s, "the rover finishes the core and runs the assay"),
        (2 * one_way + drill_s, "the science arrives on Earth"),
    ]
    # sort() on a list of tuples orders by the first element, then the second.
    timeline.sort()
    for at, text in timeline:
        show(f"T+{hms(at)}", text)
    print()
    print("  Read the gap between rows two and four. For three minutes the")
    print("  command exists and the rover has never heard of it. Read the")
    print("  gap to row seven: for six minutes the engineer has no idea")
    print("  whether it was accepted, and by the time they know, the drill")
    print("  is already several inches down.")

    head("Which is why the mission is built the way it is")
    show("commands are validated on Earth",
         "a typo caught in 200 ms, not 6 minutes")
    show("the rover validates them again",
         "it must be safe with no one watching")
    show("the rover never waits for permission",
         "it finishes what it started through a blackout")
    show("results are queued, not streamed",
         "there is nobody to stream to for hours at a time")
    show("an ack names its command",
         "replies arrive out of order and long after the fact")
    print()
    print("  Every one of those is a design decision forced by one number.")

    head("How bad does it get?")
    worst = light_delay_s(MARS_EARTH_MAX_KM)
    show("worst-case one way", hms(worst))
    show("worst-case round trip", hms(2 * worst))
    show("envelope freshness limit in the real code", hms(10800))
    print()
    print("  The real system refuses an envelope older than three hours. That")
    print("  is not arbitrary: it has to be comfortably longer than the worst")
    print("  round trip plus the time data can sit spooled waiting for a")
    print("  window, or the system would reject its own legitimate traffic.")

    try_this("""
    1. At what distance does the round trip pass one hour? Solve it, or
       loop over mars_earth_km(t) and find where it happens.
    2. Add a row to the timeline for the rover refusing the command instead.
       When does the engineer learn? Does it matter that it is the same
       delay for good news and bad?
    3. The Moon is 384,400 km away. Compute that round trip. This is why
       Apollo could hold a conversation and Mars cannot.
    4. Lower the freshness limit to 600 seconds and reason about which real
       traffic would start being rejected. Then look up max_envelope_age_s
       in marsnet/config.py.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
