"""
What a hit did to a soldier (docs/wounds.md): the game's own report of it, whose shot it was, and a bot's lost health.

What a demo holds, read off a Squad v10.3.1 demo and checked there:

- A player's soldier carries the report of its last hit, sent whole at every hit (`ServerTimestamp` changes with each):
  the damage done (`ActualDamage`), its kind (`DamageTypeClass`), and which of the engine's two events it was
  (`DamageEventClassID`: 1 one point, 2 a blast). A point's event has the engine's hit result (`HitInfo`): the place
  struck in the world, the piece of the bullet's way that ended there, and the name of the bone. A blast's has its
  middle (`Origin`), its full damage and its radii.
- The server leaves out who did it: `DamageCauser` and `PawnInstigator` name nobody, or the soldier itself (their own
  grenade, a fall, giving up).
- But the shots of everybody are in the demo with muzzle and direction, and the report with the last metres of the
  bullet's way. Of the seven bullets reported in that demo, each lay within 0.6 cm and 0.04 degrees of one recorded
  shot's line, fired 0.05 to 0.16 s before it over 3 to 64 m; the next nearest shot lay 24 cm or more off. So that
  shot is the one, and who fired it and with what is known as surely as if it were written there. A bullet that
  glanced off something before matches none: then nobody is named.
- A bot carries no report. What a demo says of a hit on a bot is the health it lost; where and by whom, only where a
  player's shot is recorded as striking it (`aim.hit_results`, which names the bone as well).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

from . import aim
from .bits import BitReader, ReadError

#: The engine's damage events, by `DamageEventClassID`.
POINT, RADIAL = 1, 2
#: A shot is the one reported where its line runs this close to the place struck, cm, and this much further for every
#: metre it flew (a bot's direction is sent to 0.0055 degrees), and points the same way to this many degrees.
NEAR = 3.0
NEAR_PER_M = 0.03
SAME_WAY = 0.3
#: Shots fall (`aim.FALL`); below the straight line this many times that is still the shot's own way.
FALLEN = 2.0
#: The report comes after the shot: by its flight at no less than this, m/s, and by what the demo's frames add.
SLOWEST = 150.0
LATE = 0.35
EARLY = 0.1
#: A bot's lost health belongs to a shot recorded as striking it this long before, seconds.
LOST = 0.4
#: Health falling by less than this is no hit (somebody bleeding loses 0.04 to 0.15 a step).
LEAST = 0.5
#: A person whose actor appears with less than full health this soon was hurt before.
NEW = 0.5

#: The table's columns this module fills.
COLUMNS = {"damage": "f", "damageKind": "s", "hitBone": "s", **{f"{w}{a}": "f" for w in ("hitLocal", "hitDir") for a in "XYZ"},
           "healthBefore": "f", "Distance": "f", "blastInner": "f", "blastOuter": "f"}
#: What hurt somebody (`squad.cause_of`), as the word 3DHeat's damage view has for it.
KINDS = {"bullet": "impact", "fragments": "explosion", "explosion": "explosion", "fall": "fall"}

Point = tuple[float, float, float]


@dataclass
class Report:
    """The game's report of a hit on a player's soldier."""

    guid: int
    t: float
    damage: float
    #: The damage type's class.
    dealt: str = ""
    #: Where it struck, cm, the way it came (a unit vector), and the bone.
    at: Point | None = None
    way: Point | None = None
    bone: str = ""
    #: A blast's middle, and to how far it does all of its harm and any at all, metres.
    middle: Point | None = None
    inner: float | None = None
    outer: float | None = None
    #: They did it themselves.
    own: bool = False


@dataclass
class Strike:
    """One hit on a person, whatever said so."""

    guid: int
    t: float
    at: Point | None = None
    way: Point | None = None
    bone: str = ""
    #: The shot it was, where that is known, and the game's report.
    shot: aim.Fired | None = None
    report: Report | None = None
    #: The health before it and after, and what it took.
    before: float | None = None
    after: float | None = None
    damage: float | None = None


def _bits(v: Any) -> BitReader | None:
    """A property kept as its bits."""
    if not isinstance(v, dict) or not isinstance(v.get("hex"), str):
        return None
    return BitReader(int.from_bytes(bytes.fromhex(v["hex"]), "little"), v["bits"])


def unit(v: Sequence[float]) -> Point | None:
    n = math.sqrt(sum(x * x for x in v))
    return (v[0] / n, v[1] / n, v[2] / n) if math.isfinite(n) and n > 1e-6 else None


def hit_info(v: Any) -> dict[str, Any] | None:
    """`HitInfo`, an engine hit result: `at` (cm, in the world), `way` (the way it flew) and `bone`; None where it does not read."""
    b = _bits(v)
    if b is None:
        return None
    try:
        flags = b.bits(8)
        b.f32()
        at = aim.vector(b)
        b.bits(48)
        if not flags & 4:
            at = aim.vector(b)
        if not flags & 8:
            b.bits(48)
        start, end = aim.vector(b), aim.vector(b)
    except ReadError:
        return None
    if not all(aim._place(p) for p in (at, start, end)):
        return None
    return {"at": tuple(at), "way": unit([b - a for a, b in zip(start, end)]), "bone": _bone(b)}


def _bone(b: BitReader) -> str:
    """The bone a hit result names, behind its objects: a string, its number, and nothing more but an index of 8 bits."""
    for at in range(b.pos, b.end - 48):
        b.pos = at
        try:
            if b.bits(1):
                continue
            n = b.i32()
            if not 2 <= n <= 64 or b.left() - n * 8 not in (32, 40):
                continue
            raw = bytes(b.u8() for _ in range(n))
        except ReadError:
            return ""
        text = raw[:-1]
        if raw[-1] == 0 and all(32 <= c < 127 for c in text):
            return text.decode("ascii")
    return ""


def reports(guid: int, props: dict[str, list[tuple[float, Any]]], value: Callable[[str, float], Any],
            name: Callable[[Any], str]) -> list[Report]:
    """Every hit reported on one player's soldier: `value` is a property's at a time, `name` the class an object is."""
    times = sorted({t for p in ("ServerTimestamp", "ActualDamage") for t, _ in props.get(p, ())})
    out = []
    for t in times:
        damage = value("ActualDamage", t)
        if not isinstance(damage, (int, float)) or isinstance(damage, bool) or damage <= 0:
            continue  # giving up and bleeding out are reported as minus 300
        r = Report(guid, t, float(damage), name(value("DamageTypeClass", t)))
        who = value("PawnInstigator", t)
        r.own = isinstance(who, dict) and who.get("guid") == guid
        # What an event does not have stays as the last one left it: only what came with this one counts.
        info = props.get("HitInfo", ())
        if any(x == t for x, _ in info) and value("DamageEventClassID", t) != RADIAL:
            hit = hit_info(value("HitInfo", t))
            if hit is not None:
                r.at, r.way, r.bone = hit["at"], hit["way"], hit["bone"]
        elif any(x == t for x, _ in props.get("Origin", ())):
            b = _bits(value("Origin", t))
            if b is not None and b.left() == 192:
                middle = [b.f64() for _ in range(3)]
                if aim._place(middle):
                    r.middle = tuple(middle)  # type: ignore[assignment]
                    r.inner, r.outer = (v / 100 if isinstance(v, float) and v > 0 else None
                                        for v in (value("InnerRadius", t), value("OuterRadius", t)))
        out.append(r)
    return out


def whose(r: Report, shots: Iterable[aim.Fired]) -> aim.Fired | None:
    """The shot a reported hit was: the one whose line it lies on; None where none does, or those of two people."""
    if r.at is None or r.way is None:
        return None
    found: list[tuple[float, aim.Fired]] = []
    for f in shots:
        d = unit(f.way) if f.way is not None else None
        if d is None:
            continue
        to = [a - b for a, b in zip(r.at, f.start)]
        along = sum(a * b for a, b in zip(to, d))
        far = along / 100
        if along <= 0 or not -EARLY <= r.t - f.t <= far / SLOWEST + LATE:
            continue
        fall = FALLEN * aim.FALL * max(0.0, far - aim.LEVEL) ** 2
        wide = NEAR + NEAR_PER_M * far
        off = [a - along * b for a, b in zip(to, d)]
        if math.hypot(off[0], off[1]) > wide + 100 * fall * abs(d[2]) or not -wide - 100 * fall <= off[2] <= wide:
            continue
        turned = math.degrees(math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(r.way, d))))))
        if turned > SAME_WAY + math.degrees(math.atan2(2 * fall, max(far, 1.0))):
            continue
        found.append((math.hypot(off[0], off[1]), f))
    if not found or len({f.shooter for _, f in found}) != 1:
        return None
    return min(found, key=lambda x: x[0])[1]


def falls(health: Iterable[tuple[float, Any]], opened: float) -> list[tuple[float, float, float]]:
    """When somebody's health fell by a hit: (time, before, after). Full health is not sent."""
    out, before = [], 100.0
    for t, v in health:
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            continue
        if before - v >= LEAST and before > 0 and t > opened + NEW:
            out.append((t, before, float(v)))
        before = float(v)
    return out


def lost(strikes: list[Strike], fell: list[tuple[float, float, float]]) -> list[tuple[float, float, float]]:
    """
    Gives each strike on one bot the health it took; what is left over. A fall belongs to the first strike before it that
    has none yet; of several strikes between two falls the demo has one sum, and the others stay without.
    """
    rest = []
    for t, before, after in fell:
        own = [s for s in strikes if s.after is None and -0.05 <= t - s.t <= LOST]
        if not own:
            rest.append((t, before, after))
            continue
        s = own[0]
        s.before, s.after, s.damage = before, after, before - max(after, 0.0)
    return rest


def in_body(at: Sequence[float] | None, way: Sequence[float] | None, pose: Sequence[float] | None, bottom: float) -> dict[str, float]:
    """
    A place and a way in the frame of a person's figure: metres forward, up from the ground they stand on, and to the
    right (`pose`: x, y, z in cm and yaw in degrees; `bottom`: the ground under that place, metres).
    """
    out: dict[str, float] = {}
    if pose is None:
        return out
    c, s = math.cos(math.radians(pose[3])), math.sin(math.radians(pose[3]))

    def turned(v: Sequence[float]) -> Point:
        return v[0] * c + v[1] * s, v[2], v[1] * c - v[0] * s

    if at is not None:
        x, y, z = turned([(a - b) / 100 for a, b in zip(at, pose)])
        out.update(hitLocalX=x, hitLocalY=y - bottom, hitLocalZ=z)
    if way is not None:
        out.update(zip(("hitDirX", "hitDirY", "hitDirZ"), turned(way)))
    return out
