#!/usr/bin/env python3
"""Lesson 9 - The dust storm that turns the sun off.

    python3 learn/lesson09_power_budget.py

Everything so far assumed the rover was alive to send anything. This lesson
is about the thing that decides whether it is.

A solar rover is a battery with a bill to pay every second: avionics, the
heaters that stop the electronics freezing at minus eighty, and whatever
science it is doing. It pays that bill from an array whose income depends on
where the sun is and how much dust is in the air between.

Do the arithmetic honestly and the mission's whole operational character
falls out of it: why science stops at night, why a long drive has to be
budgeted, and why a planet-wide dust storm is not weather but a threat to
the existence of the fleet.

Python you will meet
    numeric integration in a loop, min()/max() clamping, enum-free state via
    strings, a simulation loop with a dt, and how to print a chart in text

Mars you will meet
    solar elevation, dust optical depth (tau), panel dust accumulation,
    energy balance, safe mode, hibernation, and how a rover is actually lost

The real thing
    marsnet/environment.py  (insolation, atmospheric_transmission, DustStorm)
    marsnet/nodes/rover.py  (_thermal_and_power, _update_power_state)
"""

from __future__ import annotations

import math

from toolkit import bar, head, show, try_this

MARS_SIDEREAL_DAY_S = 88642.66
SOLAR_CONSTANT_MARS = 590.0      # W/m^2 at Mars' mean distance from the Sun
OBLIQUITY_DEG = 25.19            # Mars' axial tilt - very close to Earth's
TAU_CLEAR = 0.5                  # background dust opacity on a good sol

# The rover's power system, sized from the Mars Exploration Rovers.
PANEL_AREA_M2 = 2.2
PANEL_EFFICIENCY = 0.27
BATTERY_WH = 900.0
BASE_LOAD_W = 9.0                # avionics and clock, always on
HEATER_MAX_W = 22.0              # electrical survival heating
HEATER_SETPOINT_C = -20.0
HIBERNATE_LOAD_W = 3.5           # everything non-essential powered down

#: Radioisotope heater units: small plugs of plutonium oxide that put out
#: about a watt of heat each, forever, drawing no electrical power at all.
#: Eight of them kept the Mars Exploration Rovers alive through their
#: winters. Set this to zero in the storm run below and watch the fleet die.
RHU_THERMAL_W = 9.0

# Activity costs, on top of base and heating.
ACTIVITY_W = {"idle": 0.0, "driving": 130.0, "probing": 170.0, "analyzing": 75.0}

# State-of-charge thresholds, in percent. The gaps between them are
# hysteresis: without them a rover hovering at a threshold flips state every
# tick and floods the downlink with mode changes.
SOC_HIBERNATE = 22.0             # below this: survival only, radio off
SOC_SAFE = 40.0                  # below this: stop science, park
SOC_RESUME_SAFE = 48.0           # above this: come out of hibernation
SOC_RESUME_NOMINAL = 62.0        # above this: science again


# ---- how much sun -----------------------------------------------------------


def cos_zenith(lat_deg: float, lon_deg: float, t: float, ls_deg: float) -> float:
    """Cosine of the sun's angle from straight up. Negative means night.

    ``ls_deg`` is solar longitude - Mars' calendar. Ls 0 is northern spring
    equinox, Ls 270 is northern winter solstice. It matters enormously: at
    Ls 205 a rover at 60 degrees north is in a winter that no array survives.
    """
    dec = math.asin(math.sin(math.radians(OBLIQUITY_DEG))
                    * math.sin(math.radians(ls_deg)))
    lat = math.radians(lat_deg)
    local_sol = ((t / MARS_SIDEREAL_DAY_S) + lon_deg / 360.0 + 0.5) % 1.0
    hour_angle = 2.0 * math.pi * (local_sol - 0.5)
    return (math.sin(lat) * math.sin(dec)
            + math.cos(lat) * math.cos(dec) * math.cos(hour_angle))


def transmission(tau: float, cos_z: float) -> float:
    """Fraction of sunlight that survives the atmosphere.

    An empirical fit, not a radiative-transfer solution. The shape that
    matters: at tau 0.5 about two thirds gets through; at tau 5 a few
    percent does - not zero, because a lot of the light in a dust storm
    arrives scattered rather than direct. Those few percent are the
    difference between a rover that wakes up and one that does not.
    """
    if cos_z <= 0.0:
        return 0.0
    airmass = 1.0 / max(cos_z, 0.10)
    return math.exp(-0.7 * ((tau * airmass ** 0.6) ** 0.8))


def flux(lat: float, lon: float, t: float, tau: float, ls: float) -> float:
    cz = cos_zenith(lat, lon, t, ls)
    if cz <= 0.0:
        return 0.0
    return SOLAR_CONSTANT_MARS * cz * transmission(tau, cz)


def surface_temp_c(lat: float, lon: float, t: float, tau: float, ls: float) -> float:
    """Rough diurnal temperature. Dust is a blanket: it caps the daytime
    high and lifts the night-time low, which cuts the heating bill even as
    it destroys the generation."""
    cz = cos_zenith(lat, lon, t, ls)
    damp = 1.0 / (1.0 + 0.35 * max(0.0, tau - TAU_CLEAR))
    return -60.0 - 0.35 * abs(lat) + 45.0 * damp * max(-1.0, cz) + (8.0 if tau > 1.5 else 0.0)


def heater_w(temp_c: float, setpoint_c: float, *, cap: float) -> float:
    """Electrical watts needed to hold the box at ``setpoint_c``.

    The radioisotope units supply the first RHU_THERMAL_W of that demand for
    free. Only what is left over comes out of the battery, and in a dust
    storm - when the array is making almost nothing - 'free' is the entire
    difference between a rover that wakes up and one that does not.
    """
    if temp_c >= setpoint_c:
        return 0.0
    demand = 0.30 * (setpoint_c - temp_c)
    return min(cap, max(0.0, demand - RHU_THERMAL_W))


# ---- the simulation ---------------------------------------------------------


def simulate(lat: float, lon: float, ls: float, sols: float,
             tau_at: "callable", *, activity: str = "idle",
             start_pct: float = 85.0, dt: float = 120.0) -> list[dict]:
    """March forward in ``dt``-second steps, keeping a running energy balance.

    This is numeric integration and it is not more complicated than it
    looks: work out the watts in and the watts out right now, multiply by
    how long 'now' lasts, add it to the battery. Every physical simulation
    you will ever write is a variation on these six lines.
    """
    energy_wh = BATTERY_WH * start_pct / 100.0
    state = "nominal"
    history: list[dict] = []
    t = 0.0
    end = sols * MARS_SIDEREAL_DAY_S

    while t < end:
        tau = tau_at(t)
        temp = surface_temp_c(lat, lon, t, tau, ls)
        soc = 100.0 * energy_wh / BATTERY_WH

        # --- income
        gen_w = flux(lat, lon, t, tau, ls) * PANEL_AREA_M2 * PANEL_EFFICIENCY

        # --- outgoings
        if state == "hibernating":
            # In hibernation only the battery has to stay alive, so the box
            # is allowed to run far colder and the heating bill collapses.
            load_w = HIBERNATE_LOAD_W + heater_w(temp, -45.0, cap=10.0)
        else:
            load_w = BASE_LOAD_W + heater_w(temp, HEATER_SETPOINT_C,
                                            cap=HEATER_MAX_W)
            if state == "nominal":
                load_w += ACTIVITY_W[activity]

        energy_wh = max(0.0, min(BATTERY_WH,
                                 energy_wh + (gen_w - load_w) * dt / 3600.0))
        soc = 100.0 * energy_wh / BATTERY_WH

        # --- state machine, driven entirely by state of charge
        if state != "hibernating" and soc < SOC_HIBERNATE:
            state = "hibernating"          # radio off, nothing but survival
        elif state == "hibernating" and soc > SOC_RESUME_SAFE:
            state = "safe"
        elif state == "nominal" and soc < SOC_SAFE:
            state = "safe"                 # science suspended, still talking
        elif state == "safe" and soc > SOC_RESUME_NOMINAL:
            state = "nominal"

        history.append({"t": t, "soc": soc, "gen_w": gen_w, "load_w": load_w,
                        "tau": tau, "temp_c": temp, "state": state})
        t += dt

    return history


def clear_sky(_t: float) -> float:
    return TAU_CLEAR


def global_storm(onset: float, peak_tau: float = 5.5):
    """Return a tau(t) function for a planet-encircling dust event.

    Grow, hold, decay - the shape of the 2018 storm that ended Opportunity.
    Returning a function from a function is a *closure*: the returned
    function remembers `onset` and `peak_tau` without being handed them
    again.
    """
    grow = 1.5 * MARS_SIDEREAL_DAY_S
    hold = 1.9 * MARS_SIDEREAL_DAY_S
    decay = 3.0 * MARS_SIDEREAL_DAY_S

    def tau_at(t: float) -> float:
        dt = t - onset
        if dt < 0 or dt > grow + hold + decay:
            return TAU_CLEAR
        if dt < grow:
            f = dt / grow
            ramp = f * f * (3.0 - 2.0 * f)         # smoothstep, no jumps
        elif dt < grow + hold:
            ramp = 1.0
        else:
            f = (dt - grow - hold) / decay
            ramp = 1.0 - f * f * (3.0 - 2.0 * f)
        return TAU_CLEAR + peak_tau * ramp

    return tau_at


def plot(history: list[dict], every_hours: float = 2.0) -> None:
    step = max(1, int(every_hours * 3600 / (history[1]["t"] - history[0]["t"])))
    for row in history[::step]:
        sol = row["t"] / MARS_SIDEREAL_DAY_S
        flag = {"nominal": "  ", "safe": " *", "hibernating": " !!"}[row["state"]]
        print(f"  sol {sol:5.2f}  {bar(row['soc'] / 100.0)} {row['soc']:5.1f}%"
              f"  gen {row['gen_w']:6.1f} W  load {row['load_w']:5.1f} W"
              f"  tau {row['tau']:4.1f}{flag}")


def main() -> int:
    lat, lon, ls = -4.59, 137.44, 205.0        # Gale Crater, dust storm season

    head("One clear sol at Gale Crater")
    day = simulate(lat, lon, ls, 1.0, clear_sky, activity="idle")
    plot(day, every_hours=2.0)
    print()
    print("  Generation is zero for half of it. That is night, and no amount")
    print("  of mission planning changes it. The battery carries the rover")
    print("  through, and it is full again by mid-afternoon.")

    head("The same sol, but drilling all the way through it")
    busy = simulate(lat, lon, ls, 1.0, clear_sky, activity="probing")
    show("idle, end of sol", f"{day[-1]['soc']:.1f}%")
    show("drilling all sol, end of sol", f"{busy[-1]['soc']:.1f}%")
    print()
    print("  170 watts of drill against an array that peaks near 130. This is")
    print("  why the real rover refuses a command it cannot finish above its")
    print("  reserve - an energy check, before any of the mechanical ones.")
    print("  Lesson 10 is where that refusal lives.")

    head("Now the storm arrives")
    storm = simulate(lat, lon, ls, 9.0, global_storm(1.0 * MARS_SIDEREAL_DAY_S),
                     activity="idle")
    plot(storm, every_hours=12.0)
    print()
    print("  Read the tau column climbing and the generation collapsing with")
    print("  it. `*` is safe mode, `!!` is hibernation: radio off, no")
    print("  science, no commands accepted, nothing but staying alive.")

    lowest = min(row["soc"] for row in storm)
    dark = sum(1 for row in storm if row["state"] == "hibernating")
    total = len(storm)
    show("lowest state of charge", f"{lowest:.1f}%")
    show("time spent hibernating",
         f"{100.0 * dark / total:.0f}% of the nine sols")
    show("survived", "yes" if lowest > 0.5 else "NO - vehicle lost")
    print()
    print("  Nothing the ground can do reaches a rover in hibernation, and")
    print("  that is not a bug in the software. There is no command that")
    print("  makes sunlight. Mission control watches the tau numbers come")
    print("  down and waits.")

    head("Where the margin actually is")
    print("  Same storm, same rover, moved to different latitudes:")
    print()
    for test_lat in (-4.59, 20.0, 30.5, 38.0, 50.0):
        runs = simulate(test_lat, lon, ls, 9.0,
                        global_storm(1.0 * MARS_SIDEREAL_DAY_S))
        worst = min(row["soc"] for row in runs)
        verdict = "survives" if worst > 0.5 else "LOST"
        show(f"latitude {test_lat:+6.1f}", f"floor {worst:5.1f}%   {verdict}")
    print()
    print("  This table is why the real rover-05 sits at 30.5 N and not the")
    print("  68 N originally wanted. It is not a preference. Somebody ran")
    print("  this simulation, found the latitude where the fleet stops")
    print("  coming back, and put the rover south of it. See the comment in")
    print("  marsnet/config.py above RoverSpec('rover-05', ...).")

    try_this("""
    1. Set RHU_THERMAL_W to 0 and re-run the latitude table. Nine watts of
       heat that cost nothing move the survival line by tens of degrees of
       latitude. Now go and find why the Mars Exploration Rovers carried
       eight of them.
    2. Push peak_tau to 6.5 and find the latitude where the rover is lost.
       How much margin does the real 30.5 N siting actually have?
    3. Add panel dust: multiply generation by a factor that falls 1.2% per
       sol and never below 0.35. How many sols before it matters?
    4. Model a cleaning event - a wind gust that resets the dust factor to
       1.0 with some small probability each sol. This is what kept the real
       Mars Exploration Rovers alive for years past their design life.
    5. Remove the hysteresis: set every resume threshold equal to its trip
       threshold. Print the state each step and count the flips.
    6. The real rover is lost when the battery empties *while cold* - a
       lithium cell cracks when it freezes flat. Add that condition and see
       whether it changes which latitudes survive.
    """)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
