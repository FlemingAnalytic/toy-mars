#!/usr/bin/env python3
"""Lesson 4 - Finding a way home.

    python3 learn/lesson04_finding_a_route.py

A rover has data and wants Earth. It cannot see Earth - it has no antenna for
that. It can see one or two relays. Those relays can see each other, and some
of them can see Earth. Somewhere in that mess there may be a chain of links
that gets the data home, and if there is, we want the shortest one.

That is a graph search, and the classic answer is breadth-first search. It is
about fifteen lines, it is the same algorithm that finds the fewest moves in a
puzzle or the shortest chain of friends between two people, and it produces
the mission's "daisy chain" - relay to relay to Earth - without anybody ever
writing a rule that says "daisy chain".

Python you will meet
    deque, heapq, while loops, list slicing, building paths as lists,
    custom exceptions, and returning None vs raising

Mars you will meet
    multi-hop routing, hop-count-first with distance as a tiebreak, a hop
    budget, transit rules, and what "unroutable" means operationally

The real thing
    marsnet/routing.py  (find_path, path_to_earth, next_hop, Unroutable)
"""

from __future__ import annotations

import heapq
import math

from toolkit import head, show, try_this

MARS_RADIUS_KM = 3389.5
EARTH_RADIUS_KM = 6371.0
MARS_SIDEREAL_DAY_S = 88642.66
EARTH_DAY_S = 86164.09
MARS_MU = 42828.37
LOS_CLEARANCE_KM = 5.0

#: Mars and Earth are between 55 and 400 million km apart depending on where
#: they are in their orbits. Lesson 4 freezes the range; lesson 5 does not.
MARS_EARTH_KM = 2.2e8

Vec3 = tuple[float, float, float]


class Unroutable(Exception):
    """No path exists *right now*.

    A custom exception class is three words of code and buys you a name for
    a specific failure. The caller can then catch this one thing and do the
    correct mission response - hold the data and try again later - without
    catching genuine bugs by accident.
    """


# ---- the world (lessons 1-3, compressed) ------------------------------------

ROVERS = {
    "rover-01": (18.44, 77.45),
    "rover-03": (-14.57, 175.47),
    "rover-04": (1.95, -5.53),
}
MODULES = {                      # node_id: (altitude_km, phase_deg)
    "mod-alpha": (17032.0, 0.0),
    "mod-bravo": (17032.0, 120.0),
    "mod-charlie": (17032.0, 240.0),
}
GROUND = {                       # node_id: (lat_deg, lon_deg)
    "gs-goldstone": (35.43, -116.89),
    "gs-madrid": (40.43, -4.25),
    "gs-canberra": (-35.40, 148.98),
}
GROUND_IDS = frozenset(GROUND)   # frozenset: a set that cannot be modified


def _spin(v: Vec3, angle: float) -> Vec3:
    c, s = math.cos(angle), math.sin(angle)
    return (v[0] * c - v[1] * s, v[0] * s + v[1] * c, v[2])


def _surface(lat_deg: float, lon_deg: float, radius: float) -> Vec3:
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    return (radius * math.cos(lat) * math.cos(lon),
            radius * math.cos(lat) * math.sin(lon),
            radius * math.sin(lat))


def positions(t: float) -> dict[str, Vec3]:
    pos: dict[str, Vec3] = {}
    for nid, (lat, lon) in ROVERS.items():
        pos[nid] = _spin(_surface(lat, lon, MARS_RADIUS_KM),
                         2 * math.pi * (t % MARS_SIDEREAL_DAY_S) / MARS_SIDEREAL_DAY_S)
    for nid, (alt, phase) in MODULES.items():
        r = MARS_RADIUS_KM + alt
        a = math.radians(phase) + math.sqrt(MARS_MU / r ** 3) * t
        pos[nid] = (r * math.cos(a), r * math.sin(a), 0.0)
    for nid, (lat, lon) in GROUND.items():
        # Earth sites are computed about Earth's centre, then shifted by the
        # Mars->Earth vector so one frame covers everything.
        local = _spin(_surface(lat, lon, EARTH_RADIUS_KM),
                      2 * math.pi * (t % EARTH_DAY_S) / EARTH_DAY_S)
        pos[nid] = (local[0] + MARS_EARTH_KM, local[1], local[2])
    return pos


def _clears(a: Vec3, b: Vec3, c: Vec3, radius: float) -> bool:
    ac = (a[0] - c[0], a[1] - c[1], a[2] - c[2])
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ab2 = ab[0] ** 2 + ab[1] ** 2 + ab[2] ** 2
    if ab2 == 0.0:
        return True
    s = -(ac[0] * ab[0] + ac[1] * ab[1] + ac[2] * ab[2]) / ab2
    if s <= 0.0 or s >= 1.0:
        return True
    p = (a[0] + ab[0] * s - c[0], a[1] + ab[1] * s - c[1], a[2] + ab[2] * s - c[2])
    return math.sqrt(p[0] ** 2 + p[1] ** 2 + p[2] ** 2) >= radius


def has_los(a: Vec3, b: Vec3) -> bool:
    """Blocked by Mars at the origin, or by Earth out at MARS_EARTH_KM."""
    return (_clears(a, b, (0.0, 0.0, 0.0), MARS_RADIUS_KM + LOS_CLEARANCE_KM)
            and _clears(a, b, (MARS_EARTH_KM, 0.0, 0.0),
                        EARTH_RADIUS_KM + LOS_CLEARANCE_KM))


def links_at(t: float) -> tuple[dict[str, Vec3], dict[str, set[str]]]:
    pos = positions(t)
    links: dict[str, set[str]] = {nid: set() for nid in pos}

    def connect(a: str, b: str) -> None:
        if has_los(pos[a], pos[b]):
            links[a].add(b)
            links[b].add(a)

    for r in ROVERS:
        for m in MODULES:
            connect(r, m)
    mids = list(MODULES)
    for i, a in enumerate(mids):
        for b in mids[i + 1:]:
            connect(a, b)
        for g in GROUND:
            connect(a, g)
    return pos, links


def range_km(pos: dict[str, Vec3], a: str, b: str) -> float:
    pa, pb = pos[a], pos[b]
    return math.sqrt(sum((pa[i] - pb[i]) ** 2 for i in range(3)))


# ---- the search -------------------------------------------------------------


def find_path(pos: dict[str, Vec3], links: dict[str, set[str]],
              src: str, targets: set[str], *, max_hops: int = 4) -> list[str]:
    """Fewest-hop path from ``src`` to any node in ``targets``.

    The frontier is a heap of ``(hops, total_range_km, path)``. Python
    compares tuples left to right, so popping the smallest gives you the
    fewest hops first and, among equal hop counts, the physically shortest
    route. That secondary sort is not decoration: a shorter route means less
    light delay and a stronger signal.

    ``best`` remembers the cheapest way we have already found to each node,
    so we do not explore a worse way to somewhere we have already reached.
    ``max_hops`` bounds the search: every extra hop is another spacecraft
    that has to store and forward, and four is as far as this mission is
    willing to chain.
    """
    if src in targets:
        return [src]

    heap: list[tuple[int, float, list[str]]] = [(0, 0.0, [src])]
    best: dict[str, tuple[int, float]] = {src: (0, 0.0)}

    while heap:
        hops, dist, path = heapq.heappop(heap)
        node = path[-1]
        if node in targets and len(path) > 1:
            return path
        if hops >= max_hops:
            continue
        for nxt in sorted(links.get(node, set())):
            if nxt in path:
                continue                      # never loop back on ourselves
            # A rover is an endpoint, never a transit node. Relaying somebody
            # else's data would spend a power budget it needs for science.
            if nxt in ROVERS and nxt not in targets:
                continue
            cand = (hops + 1, dist + range_km(pos, node, nxt))
            if nxt in best and best[nxt] <= cand:
                continue
            best[nxt] = cand
            heapq.heappush(heap, (cand[0], cand[1], path + [nxt]))

    raise Unroutable(f"no path from {src} to Earth within {max_hops} hops")


def path_to_earth(t: float, src: str) -> list[str]:
    pos, links = links_at(t)
    return find_path(pos, links, src, set(GROUND_IDS))


def main() -> int:
    head("One rover, one sol, every route it gets")
    print("  Each row is the actual chain of spacecraft the data would take:")
    print()
    for hours in range(0, 25, 3):
        t = hours * 3600.0
        try:
            path = path_to_earth(t, "rover-01")
            pretty = " -> ".join(p.replace("mod-", "").replace("gs-", "")
                                 for p in path)
            show(f"t = {hours:2d}h", f"{len(path) - 1} hops: {pretty}")
        except Unroutable:
            show(f"t = {hours:2d}h", "no route - hold the data")

    head("The daisy chain nobody wrote")
    print("  Two hops every time above - relay, Earth. Sample the whole sol")
    print("  a minute at a time, across all three rovers, and a rarer shape")
    print("  turns up:")
    print()
    shapes: dict[int, int] = {}
    example: list[str] | None = None
    example_t = 0.0
    for minute in range(int(MARS_SIDEREAL_DAY_S // 60)):
        t = minute * 60.0
        for rid in ROVERS:
            try:
                path = path_to_earth(t, rid)
            except Unroutable:
                shapes[0] = shapes.get(0, 0) + 1
                continue
            hops = len(path) - 1
            shapes[hops] = shapes.get(hops, 0) + 1
            if hops == 3 and example is None:
                example, example_t = path, t
    total = sum(shapes.values())
    for hops in sorted(shapes):
        label = "no route" if hops == 0 else f"{hops} hops"
        show(label, f"{shapes[hops]:5d} of {total} samples "
                    f"({100.0 * shapes[hops] / total:4.1f}%)")

    if example is not None:
        print()
        show("first 3-hop route, at t =", f"{example_t / 3600:.2f} h")
        show("", " -> ".join(example))
        _, links = links_at(example_t)
        # Why did it need three? Because the one relay the rover could see
        # had no Earth site in its own visibility set.
        first_relay = example[1]
        show(f"{first_relay} could see", ", ".join(sorted(links[first_relay])))
        show("...of which Earth sites:",
             ", ".join(sorted(links[first_relay] & GROUND_IDS)) or "none")
    print()
    print("  That is the daisy chain from the mission brief. Search the real")
    print("  source for the phrase and you will only find it in comments:")
    print("  nobody implemented it. It is what breadth-first search does on")
    print("  its own when the direct route is missing.")

    head("Every rover, right now")
    for rid in sorted(ROVERS):
        try:
            path = path_to_earth(0.0, rid)
            show(rid, " -> ".join(p.replace("mod-", "").replace("gs-", "")
                                  for p in path))
        except Unroutable as exc:
            show(rid, f"UNROUTABLE ({exc})")

    head("What a hop budget costs you")
    pos, links = links_at(0.0)
    for budget in (1, 2, 3, 4):
        try:
            path = find_path(pos, links, "rover-03", set(GROUND_IDS),
                             max_hops=budget)
            show(f"max_hops = {budget}", " -> ".join(path))
        except Unroutable:
            show(f"max_hops = {budget}", "no route found")
    print()
    print("  Raising the budget finds routes a tighter one cannot. It also")
    print("  means more spacecraft holding your data and more delay. That is")
    print("  a mission trade, not a coding preference.")

    try_this("""
    1. Make find_path sort only by hops - drop the distance from the tuple.
       Do any routes change? Compare the total range of the chains.
    2. Remove the `if nxt in ROVERS` guard and see whether any path starts
       routing through another rover. Why is that bad on a real mission?
    3. Return None instead of raising Unroutable. Then look at every call
       site and count how many now need an `if path is None` check. This is
       the argument for exceptions in one paragraph.
    4. Write next_window(src, t): step forward in ten-minute jumps until
       path_to_earth stops raising, and report how long the wait is. The
       real one is in marsnet/routing.py and tells an engineer 'your command
       reaches rover-05 in 34 minutes'.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
