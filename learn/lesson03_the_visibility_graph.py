#!/usr/bin/env python3
"""Lesson 3 - The network is a shape that changes every minute.

    python3 learn/lesson03_the_visibility_graph.py

Lesson 2 answered "can these two see each other". Ask that question for every
pair of nodes at one instant and you get a *graph*: who is connected to whom,
right now. Ask it again a minute later and you get a different graph.

That is the single most important idea in the whole system. There is no fixed
network diagram to draw. There is a function from time to a diagram.

Python you will meet
    dict, set, dataclass, nested loops, the ``|`` union operator, sorted(),
    and why a dict-of-sets is the natural way to hold a graph

Mars you will meet
    the visibility graph, node kinds, why rovers only talk to orbiters,
    and how the shape of the fleet moves over a sol

The real thing
    marsnet/orbit.py  (Snapshot, snapshot)
    marsnet/config.py (ROVERS, MODULES, GROUND_SITES)
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from toolkit import head, show, try_this

MARS_RADIUS_KM = 3389.5
MARS_SIDEREAL_DAY_S = 88642.66
MARS_MU = 42828.37
LOS_CLEARANCE_KM = 5.0

Vec3 = tuple[float, float, float]


# ---- who is in this mission -------------------------------------------------
#
# A @dataclass is Python's way of saying "this is a record with these fields".
# It writes __init__, __repr__ and __eq__ for you. `frozen=True` makes an
# instance immutable, which is right for a spec: the mission's topology is
# not something any function should be able to edit at runtime.


@dataclass(frozen=True)
class RoverSpec:
    node_id: str
    name: str
    lat_deg: float
    lon_deg: float


@dataclass(frozen=True)
class ModuleSpec:
    node_id: str
    name: str
    altitude_km: float
    phase_deg: float


# A trimmed-down fleet: the real one has six rovers, five relays and three
# Earth sites. Three and three is enough to see the behaviour.
ROVERS = (
    RoverSpec("rover-01", "Cinnabar", 18.44, 77.45),
    RoverSpec("rover-03", "Ochre", -14.57, 175.47),
    RoverSpec("rover-04", "Sienna", 1.95, -5.53),
)
#: Three high relays 120 degrees apart, plus one low one. 17,032 km is not an
#: arbitrary altitude: a circular orbit there takes 24.6 hours, which is one
#: sol, so a relay at that height hangs over the same patch of Mars forever.
#: It is the Martian equivalent of a geostationary satellite. The low one at
#: 4,400 km laps the planet four times a sol instead.
MODULES = (
    ModuleSpec("mod-alpha", "Alpha", 17032.0, 0.0),
    ModuleSpec("mod-bravo", "Bravo", 17032.0, 120.0),
    ModuleSpec("mod-charlie", "Charlie", 17032.0, 240.0),
    ModuleSpec("mod-delta", "Delta", 4400.0, 0.0),
)


# ---- positions and visibility, from lessons 1 and 2 ------------------------


def rover_position(spec: RoverSpec, t: float) -> Vec3:
    lat, lon = math.radians(spec.lat_deg), math.radians(spec.lon_deg)
    x = MARS_RADIUS_KM * math.cos(lat) * math.cos(lon)
    y = MARS_RADIUS_KM * math.cos(lat) * math.sin(lon)
    z = MARS_RADIUS_KM * math.sin(lat)
    turned = 2.0 * math.pi * (t % MARS_SIDEREAL_DAY_S) / MARS_SIDEREAL_DAY_S
    c, s = math.cos(turned), math.sin(turned)
    return (x * c - y * s, x * s + y * c, z)


def module_position(spec: ModuleSpec, t: float) -> Vec3:
    r = MARS_RADIUS_KM + spec.altitude_km
    n = math.sqrt(MARS_MU / (r ** 3))
    a = math.radians(spec.phase_deg) + n * t
    return (r * math.cos(a), r * math.sin(a), 0.0)


def has_los(a: Vec3, b: Vec3) -> bool:
    radius = MARS_RADIUS_KM + LOS_CLEARANCE_KM
    abv = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ab2 = abv[0] ** 2 + abv[1] ** 2 + abv[2] ** 2
    if ab2 == 0.0:
        return True
    s = -(a[0] * abv[0] + a[1] * abv[1] + a[2] * abv[2]) / ab2
    if s <= 0.0 or s >= 1.0:
        return True
    cx, cy, cz = a[0] + abv[0] * s, a[1] + abv[1] * s, a[2] + abv[2] * s
    return math.sqrt(cx * cx + cy * cy + cz * cz) >= radius


# ---- the graph --------------------------------------------------------------


@dataclass
class Snapshot:
    """Every position and every usable link, frozen at one instant.

    ``links`` maps a node id to the *set* of node ids it can see. A set,
    not a list, for two reasons: membership tests are instant, and a link
    added twice (once from each end) does not become a duplicate.
    """

    t: float
    positions: dict[str, Vec3]
    links: dict[str, set[str]]

    def visible_from(self, node_id: str) -> set[str]:
        # .get with a default beats [] here: asking about a node with no
        # links should give you an empty set, not a KeyError.
        return self.links.get(node_id, set())

    def range_km(self, a: str, b: str) -> float:
        pa, pb = self.positions[a], self.positions[b]
        return math.sqrt(sum((pa[i] - pb[i]) ** 2 for i in range(3)))


def snapshot(t: float) -> Snapshot:
    """Build the whole graph at time ``t``."""
    pos: dict[str, Vec3] = {}
    for r in ROVERS:
        pos[r.node_id] = rover_position(r, t)
    for m in MODULES:
        pos[m.node_id] = module_position(m, t)

    links: dict[str, set[str]] = {nid: set() for nid in pos}

    def connect(a: str, b: str) -> None:
        """Links are symmetric: if A can see B then B can see A."""
        if has_los(pos[a], pos[b]):
            links[a].add(b)
            links[b].add(a)

    # Rovers talk only to orbiters. This is a *design decision*, not physics:
    # a rover has a small antenna and a tight power budget, so it carries no
    # direct-to-Earth high gain and never relays for anybody else.
    for r in ROVERS:
        for m in MODULES:
            connect(r.node_id, m.node_id)

    # Orbiters cross-link to each other. This one loop is what makes it
    # possible for a rover on the far side of Mars to reach Earth at all.
    mids = [m.node_id for m in MODULES]
    for i, a in enumerate(mids):
        for b in mids[i + 1:]:          # i+1 avoids pairing a node with itself
            connect(a, b)               # and avoids testing each pair twice

    return Snapshot(t=t, positions=pos, links=links)


def main() -> int:
    head("The graph at t = 0")
    snap = snapshot(0.0)
    for nid in sorted(snap.links):
        seen = sorted(snap.visible_from(nid))
        show(nid, ", ".join(seen) if seen else "(nothing - isolated)")
    print()
    print("  Read the rover rows. Any rover with an empty row is out of")
    print("  contact this instant: not broken, not lost, just facing away.")

    head("Which links are stable, and which churn")
    print("  Sample rover-01's sky every two hours through a sol:")
    print()
    for hours in range(0, 25, 2):
        seen = sorted(snapshot(hours * 3600.0).visible_from("rover-01"))
        show(f"t = {hours:2d}h", ", ".join(s.replace("mod-", "") for s in seen))
    print()
    print("  The high relays are almost fixed in the rover's sky - that is")
    print("  the point of a one-sol orbit. Delta, four times faster, rises")
    print("  and sets repeatedly. A high constellation gives you a reliable")
    print("  link; a low one gives you close range and short contacts. The")
    print("  real mission flies both for exactly that reason.")

    head("What does the constellation actually buy?")
    print("  Sample every ten minutes across a whole sol, and count the")
    print("  fraction of it in which each rover can see *any* relay:")
    print()
    step = 600.0                        # sample every ten minutes
    samples = int(MARS_SIDEREAL_DAY_S / step)

    def coverage(fleet: tuple[ModuleSpec, ...]) -> dict[str, float]:
        """Fraction of a sol each rover can see something.

        Reassigning the module-level MODULES is a blunt instrument, and it
        is also exactly what a quick experiment looks like. The `global`
        keyword is what lets a function rebind a module-level name at all.
        """
        global MODULES
        keep, MODULES = MODULES, fleet
        try:
            hits = {r.node_id: 0 for r in ROVERS}
            for i in range(samples):
                s = snapshot(i * step)
                for r in ROVERS:
                    if s.visible_from(r.node_id):
                        hits[r.node_id] += 1
            return {k: 100.0 * v / samples for k, v in hits.items()}
        finally:
            MODULES = keep               # put it back even if something raised

    full = coverage(MODULES)
    one = coverage(MODULES[:1])
    for r in ROVERS:
        show(r.name, f"{full[r.node_id]:5.1f}% with four relays   "
                     f"{one[r.node_id]:5.1f}% with Alpha alone")
    print()
    print("  With the full constellation, everybody is always covered. With")
    print("  Alpha alone the answer is 100% or 0% and nothing between: a")
    print("  one-sol orbit parks the relay over one face of the planet, so")
    print("  a rover is either under it forever or never. Ochre, on the far")
    print("  side, would never speak again.")
    print()
    print("  That is what the spacing is for. And note what it is *not*:")
    print("  'can see a relay' is not 'can reach Earth'. The relay it sees")
    print("  may itself be behind Mars. That is lesson 4.")

    try_this("""
    1. Delete mod-charlie from MODULES and re-run the coverage numbers. How
       much does the third relay buy?
    2. Add a rover at the south pole (lat -85). Does it do better or worse
       than the equatorial ones against equatorial relays?
    3. Print the range_km between a rover and each visible relay. Which is
       nearest is not always which is highest in the sky - why?
    4. Change the cross-link loop to `for b in mids` (no slice). What breaks,
       and what does connect() do about it?
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
