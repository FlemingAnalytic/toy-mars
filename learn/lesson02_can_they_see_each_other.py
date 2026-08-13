#!/usr/bin/env python3
"""Lesson 2 - Can they see each other?

    python3 learn/lesson02_can_they_see_each_other.py

Radio goes in straight lines. Mars is a solid ball three thousand kilometres
across sitting in the middle of everything. So the question "can A talk to B"
is really the question "does the straight line from A to B miss the planet".

That is a piece of school geometry, and getting one detail of it wrong makes
every rover in the mission permanently unreachable. This lesson gets it
wrong first, on purpose, so you can see the failure.

Python you will meet
    dot products by hand, early returns, boolean functions, docstrings that
    explain a *decision* rather than restating the code

Mars you will meet
    line of sight, occlusion by a body, clearance margin, and the endpoint
    rule that keeps a rover from being blocked by the planet it stands on

The real thing
    marsnet/orbit.py  (clears_sphere, has_los)
"""

from __future__ import annotations

import math

from toolkit import head, show, try_this

MARS_RADIUS_KM = 3389.5

#: A ray that grazes the surface is not a usable link: there is terrain and
#: there is atmosphere in the way. Demand a few km of daylight under it.
LOS_CLEARANCE_KM = 5.0

Vec3 = tuple[float, float, float]


# ---- vector arithmetic, written out ----------------------------------------
#
# Real code would import numpy. Written out, you can see that a dot product
# is three multiplications and two additions, and nothing more.


def sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(a: Vec3, k: float) -> Vec3:
    return (a[0] * k, a[1] * k, a[2] * k)


def dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def norm(a: Vec3) -> float:
    return math.sqrt(dot(a, a))


# ---- the wrong version ------------------------------------------------------


def clears_sphere_naive(a: Vec3, b: Vec3, radius_km: float) -> bool:
    """Does the *infinite line* through a and b miss a sphere at the origin?

    This is the version everybody writes first. It finds the point on the
    line closest to the centre and asks whether that point is outside the
    sphere. It is correct about lines and wrong about mission links, and
    lesson 2's whole point is why.
    """
    ab = sub(b, a)
    ac = sub(a, (0.0, 0.0, 0.0))
    s = -dot(ac, ab) / dot(ab, ab)           # how far along a->b the closest point is
    closest = add(a, scale(ab, s))
    return norm(closest) >= radius_km


# ---- the right version ------------------------------------------------------


def clears_sphere(a: Vec3, b: Vec3, centre: Vec3, radius_km: float) -> bool:
    """Does the *segment* from a to b miss the sphere?

    The fix is the two lines guarding ``s``. ``s`` is a fraction along the
    segment: 0.0 is at a, 1.0 is at b. If the closest approach happens at
    s <= 0 or s >= 1 then it happens *outside* the segment - behind one
    endpoint or beyond the other - and the actual path between the two
    points never went near the sphere.

    Without that guard, a rover standing on Mars is always "blocked" by
    Mars: it sits exactly one planetary radius from the centre, so the
    closest approach of its line to the centre is the rover itself, and the
    test says no link, forever, to anybody.
    """
    ac = sub(a, centre)
    ab = sub(b, a)
    ab2 = dot(ab, ab)
    if ab2 == 0.0:                            # a and b are the same point
        return norm(ac) >= radius_km
    s = -dot(ac, ab) / ab2
    if s <= 0.0 or s >= 1.0:
        return True                           # closest approach is off the segment
    closest = add(a, scale(ab, s))
    return norm(sub(closest, centre)) >= radius_km


def has_los(a: Vec3, b: Vec3) -> bool:
    """The mission's actual question, with the clearance margin applied."""
    return clears_sphere(a, b, (0.0, 0.0, 0.0),
                         MARS_RADIUS_KM + LOS_CLEARANCE_KM)


# ---- a few places to test with ---------------------------------------------


def surface(lat_deg: float, lon_deg: float) -> Vec3:
    lat, lon = math.radians(lat_deg), math.radians(lon_deg)
    return (MARS_RADIUS_KM * math.cos(lat) * math.cos(lon),
            MARS_RADIUS_KM * math.cos(lat) * math.sin(lon),
            MARS_RADIUS_KM * math.sin(lat))


def orbit(lon_deg: float, altitude_km: float) -> Vec3:
    lon = math.radians(lon_deg)
    r = MARS_RADIUS_KM + altitude_km
    return (r * math.cos(lon), r * math.sin(lon), 0.0)


def main() -> int:
    rover = surface(0.0, 0.0)                 # equator, longitude zero
    overhead = orbit(0.0, 17032.0)            # directly above it
    horizon = orbit(75.0, 17032.0)            # 75 degrees round, low in its sky
    far_side = orbit(180.0, 17032.0)          # exactly opposite - behind Mars

    head("The naive test says the rover can see nothing at all")
    show("straight overhead", clears_sphere_naive(rover, overhead, MARS_RADIUS_KM))
    show("low in the sky", clears_sphere_naive(rover, horizon, MARS_RADIUS_KM))
    show("behind the planet", clears_sphere_naive(rover, far_side, MARS_RADIUS_KM))
    print()
    print("  Three Falses. The rover is standing on the sphere, so the line")
    print("  through it touches the sphere. Technically true, operationally")
    print("  useless: this mission would never send a single packet.")

    head("The segment test answers the question we actually asked")
    show("straight overhead", has_los(rover, overhead))
    show("low in the sky", has_los(rover, horizon))
    show("behind the planet", has_los(rover, far_side))
    print()
    print("  Two links and one occlusion, which is what a person looking at")
    print("  the geometry would say.")

    head("Where the horizon actually falls")
    print("  Sweep a relay round the planet and find where it sets:")
    print()
    last = True
    for deg in range(0, 181, 5):
        seen = has_los(rover, orbit(float(deg), 17032.0))
        if seen != last:
            print(f"    the link drops between {deg - 5} and {deg} degrees "
                  f"of separation")
            last = seen
    print()
    print("  Everything past that angle is a rover that is working perfectly")
    print("  and cannot be heard. Lesson 4 is how the mission gets around it.")

    try_this("""
    1. Raise the relay to 30,000 km and re-run the sweep. Does the link
       survive further round the planet? Why would it?
    2. Set LOS_CLEARANCE_KM to 0 and to 200 and watch the horizon move. What
       would a large value be modelling?
    3. Two relays on opposite sides at 17,032 km - can they see each other
       over the top of Mars? Try has_los(orbit(0, 17032), orbit(180, 17032)).
       This one result is what makes lesson 4 possible.
    4. In the real code, has_los checks Earth as well as Mars, because an
       Earth ground station can be on the wrong side of Earth. Add a second
       clears_sphere call and a second centre.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
