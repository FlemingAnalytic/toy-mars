#!/usr/bin/env python3
"""Lesson 1 - Where everything is.

    python3 learn/lesson01_where_things_are.py

Nothing in this mission works until you can answer one question: at time t,
where is each thing? A rover is stuck to a spinning planet. A relay is
falling around that planet in a circle. Both are just three numbers - x, y, z
- that change with t.

Python you will meet
    tuples, functions, math, f-strings, list comprehensions, constants

Mars you will meet
    the Mars-centred frame, latitude/longitude to x/y/z, planet rotation,
    circular orbits and why higher orbits are slower

The real thing
    marsnet/orbit.py  (rover_position, module_position)
    marsnet/config.py (the constants below, at full precision)
"""

from __future__ import annotations

import math

from toolkit import head, show, try_this

# ---- Constants -------------------------------------------------------------
#
# ALL_CAPS names are a Python convention meaning "do not reassign this". The
# language will not stop you; other programmers will.

MARS_RADIUS_KM = 3389.5
MARS_SIDEREAL_DAY_S = 88642.66   # one sol - Mars turns once in 24h 37m
MARS_MU = 42828.37               # gravitational parameter, km^3/s^2

# A point in space is a tuple of three floats. Not a class, not a list: a
# tuple is immutable, so a position you hand to another function cannot be
# edited behind your back.
Vec3 = tuple[float, float, float]


# ---- Turning a place into a point -------------------------------------------


def geodetic_to_xyz(lat_deg: float, lon_deg: float, radius_km: float) -> Vec3:
    """Latitude and longitude on a sphere -> x, y, z from its centre.

    Everything in trigonometry is in radians, and everything humans write
    down is in degrees, so the first two lines of almost every geometry
    function you will ever write are conversions.
    """
    lat = math.radians(lat_deg)
    lon = math.radians(lon_deg)
    return (
        radius_km * math.cos(lat) * math.cos(lon),
        radius_km * math.cos(lat) * math.sin(lon),
        radius_km * math.sin(lat),          # z is the spin axis: +z is north
    )


def rotate_z(v: Vec3, angle_rad: float) -> Vec3:
    """Spin a point about the z axis. This is how a planet turns."""
    c, s = math.cos(angle_rad), math.sin(angle_rad)
    return (v[0] * c - v[1] * s, v[0] * s + v[1] * c, v[2])


def rover_position(lat_deg: float, lon_deg: float, t: float) -> Vec3:
    """Where a rover is at time ``t``, in the frame the whole mission uses.

    The rover never moves relative to the ground under it (unless it drives),
    but the ground moves: one full turn per sol. So we work out where it sits
    on the sphere, then rotate that by however far Mars has turned by t.

    ``t % MARS_SIDEREAL_DAY_S`` is the modulo operator - the remainder after
    dividing. It converts "seconds since the mission started" into "seconds
    into the current sol", which is what an angle needs.
    """
    body = geodetic_to_xyz(lat_deg, lon_deg, MARS_RADIUS_KM)
    turned = 2.0 * math.pi * (t % MARS_SIDEREAL_DAY_S) / MARS_SIDEREAL_DAY_S
    return rotate_z(body, turned)


def module_position(altitude_km: float, phase_deg: float, t: float) -> Vec3:
    """Where an orbiting relay is at time ``t``, on a circular equatorial orbit.

    Two lines of physics do all the work:

        r = planet radius + altitude          how far out it is
        n = sqrt(mu / r^3)                    how fast it sweeps, rad/s

    That second one is Kepler's third law. Notice ``r`` is cubed under a
    square root: double your altitude and you do not go half the speed, you
    go about a third. A relay at 17,000 km takes most of a sol to go round;
    one at 4,400 km laps it several times.
    """
    r = MARS_RADIUS_KM + altitude_km
    n = math.sqrt(MARS_MU / (r ** 3))
    angle = math.radians(phase_deg) + n * t
    return (r * math.cos(angle), r * math.sin(angle), 0.0)


def norm(v: Vec3) -> float:
    """Length of a vector - Pythagoras in three dimensions."""
    return math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)


def orbital_period_s(altitude_km: float) -> float:
    r = MARS_RADIUS_KM + altitude_km
    return 2.0 * math.pi * math.sqrt(r ** 3 / MARS_MU)


# ---- The demo ---------------------------------------------------------------


def main() -> int:
    head("A rover sits still and travels 820 km/h anyway")
    # Cinnabar, the real rover-01, in Jezero Crater.
    for hours in (0, 6, 12, 18):
        t = hours * 3600.0
        x, y, z = rover_position(18.44, 77.45, t)
        show(f"t = {hours:2d}h", f"x={x:9.1f}  y={y:9.1f}  z={z:8.1f}", "km")
    print()
    print("  Same rock, same rover, four different places in the frame.")
    print("  That is the planet turning underneath it, and it is the reason")
    print("  a relay overhead at breakfast is gone by lunch.")

    head("Two orbits, two very different lives")
    for name, alt in (("Alpha  (high)", 17032.0), ("Delta  (low)", 4400.0)):
        period = orbital_period_s(alt)
        show(name, f"{period / 3600:5.2f} h per lap  "
                   f"({MARS_SIDEREAL_DAY_S / period:4.1f} laps per sol)")
    print()
    print("  A high relay hangs almost still over one face of Mars: reliable,")
    print("  but it cannot see the other side. A low one sweeps the whole")
    print("  planet quickly: it sees everyone, but only briefly. The mission")
    print("  flies three high and two low, so it gets both.")

    head("Distances are large and the numbers are honest")
    r = rover_position(18.44, 77.45, 0.0)
    m = module_position(17032.0, 0.0, 0.0)
    gap = norm((m[0] - r[0], m[1] - r[1], m[2] - r[2]))
    show("rover to high relay", f"{gap:,.0f}", "km")
    show("that many light-seconds", f"{gap / 299792.458:.3f}", "s")
    print()
    print("  Under a tenth of a second. Hold on to that number - in lesson 5")
    print("  the same calculation to Earth comes back in minutes.")

    try_this("""
    1. Move the rover to the north pole: rover_position(90, 0, t). Why do x
       and y barely change while it rotates?
    2. Print the module position every hour for a sol and watch x and y
       trace a circle.
    3. Work out the altitude of an *areostationary* orbit - one whose period
       is exactly one sol. Rearrange the period formula, or just try values
       until orbital_period_s() returns 88642.66.
    4. Add a z component to module_position by tilting the orbit. The real
       one does this with an inclination angle; see marsnet/orbit.py.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
