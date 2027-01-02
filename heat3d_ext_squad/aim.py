"""
Where the shots went: the ends of the shots, whom they struck, and whom they narrowly missed (docs/aim.md).

What a demo holds, read off Squad v10.3.1 demos and checked there:

- A gun's shot comes as `MulticastFireMultipleProjectileEffects` with its muzzle, its direction (the spread already in it:
  shots end within 0.01 degrees of it to the side) and `HitResultsZeroBased`: an array, one element for everything the
  shot met, in order. The last one is where it ended. An element's payload begins with 9 flag bits (low byte 0xED or
  0xE5) where the shot was stopped; one it went through has 3 bits, its point in tenths, 28 bits not known, then the same
  hit result: flags, place (whole centimetres), normal, the start and end of the trace, then the packed net GUIDs of
  the surface, the object and its part. An element on a person is longer and holds more between: there the person's GUID
  is found by the mesh's behind it, and counts only where that person stood at the element's point.
- A bot's shot comes as `MulticastFire` with 33 bytes: a flag bit, the muzzle as three doubles, and the direction as
  three angles of 16 bits, each behind a flag bit. Nothing says where it ended. A grenade's throw has the same call
  with other bytes: not read.
- A rocket or shell with a number (`MulticastFireProjectileWithId`) ends in `MulticastOnImpact` with a whole engine hit
  result - but its place counts from the origin of the object struck. For the ground that origin follows from the
  launches themselves: every rocket flies its line, so three or more of them fix it (`grounds`), or nothing is said.
- Which side a bot fights on. The place it aims at (`AimAtTargetLocation`) is there too, but no measure of where a shot
  went: on 13,751 shots it lay 16 degrees off the shot's own direction (the median), while that direction pointed within
  2 degrees of somebody of the other side. So it is not written as the shot's aim.

A shot whose end is not recorded is followed along its direction to the person of the other side it pointed at most
nearly, and no further: anything may stand in the way behind them. Something may stand before them as well, and the demo
holds no walls. How often shows in the bots' health, whose every fall it does hold: where another shot of the same second had
wounded, so that the way was open, nine in ten lines through the middle of a chest wounded within 0.4 s (51 lines of one match);
of all such lines, half as many. So about half of the bots' shots end in cover.

Which ones, the people themselves tell: where somebody walked there is no wall. Of the chest lines that ran over walked ground
all the way (`Walked`), 72 in 100 wounded (95 lines; past 30 m 79), of the others 37 (352 lines; past 30 m 35), in both halves
of the match alike. So a bot's near miss is written only where its way was open by that measure, or where the same shooter
wounded the same person within a second; four in five of those ways are open. The others are counted (`wayUnknown`), not told.
`missLevel` stays 0: no level was asked.
"""

from __future__ import annotations

import bisect
import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Hashable, Iterable, Sequence

import numpy as np

from . import heat3d_pass as hp
from .bits import BitReader, ReadError

#: An element of a stopped shot, by its low byte.
STOPPED = (0xED, 0xE5)
#: Bits between a passed-through element's point and its hit result (not known what they hold).
BETWEEN = 28
#: A person's mesh, the component a hit on them names.
PERSON_MESH = "CharacterMesh0"
#: A person struck stood no further than this from the element's point, cm.
STRUCK = 160.0
#: Shots fall by about this much times the distance squared (1/m; measured on 270 shots of 10 weapons between 60 and
#: 370 m: 2.0 to 2.4e-5), which bends the straight line between muzzle and end by a quarter of it at most.
FALL = 2.2e-5
#: The same shots fly level for their first metres.
LEVEL = 50.0
#: Near misses: "near" is 0.5 m from the body's box and rows go to 2 m, as in the other games of rifles (CS2, Ready or
#: Not). One shooter's shots at one person with gaps under 2 s are one situation.
LIMITS = hp.Limits(near=0.5, far=2.0, landed=2.0, cover=10.0, ground=0.5, burst=2.0)
#: The same for what bursts (rockets, shells and launched grenades: the shots with a number), as in Arma.
BLAST = hp.Limits(near=10.0, far=50.0, landed=50.0, cover=10.0, ground=0.5, burst=2.0)
#: Lines meet the persons they struck within 0.11 m to the side; a running one is known every 0.13 s.
NEAR_ACCURACY = 0.3
#: A shot whose end is not recorded: followed this far at most, metres; at a person no further off its line than this,
#: degrees (or `LIMITS.near`); and on past them by this, metres, so that its nearest point is not its end.
REACH = 200.0
POINTED = 8.0
PAST = 1.0
#: A person's place is carried between two samples closer than this, seconds; else it holds until the next (a person who
#: stands still sends nothing).
STEP = 0.6
#: Walked ground: cells this wide and high (metres); a line is over it where, every half metre, somebody was in a cell beside
#: it, at its height or up to two below. The first metre and the last half are the shooter's and the target's own.
CELL = 0.5
STOREY = 1.0
#: A person whose health falls this soon after a line through them was wounded by it; that way is open this long.
WOUNDED = 0.4
OPEN = 1.0
#: A strike and a death this close (seconds) are one; a bot's shot through the same person this long before leaves it open.
SAME = 0.15
DOUBT = 0.4
#: A straight piece of a shot's way, metres; and the most pieces.
PIECE = 40.0
PIECES = 200
#: A place further out than this (cm) is no place of a map: bits misread.
WORLD = 1e7

#: Boxes by stance (half length, half width, bottom, top; metres from the actor's place, the middle of a standing person).
#: A player's place sinks as they crouch and lie down; a bot's does not.
PLAYER = {"stand": hp.Body(0.25, 0.3, -0.9, 0.9), "crouch": hp.Body(0.35, 0.3, -0.6, 0.6),
          "prone": hp.Body(0.9, 0.3, -0.3, 0.25)}
BOT = {"stand": hp.Body(0.25, 0.3, -0.9, 0.9), "crouch": hp.Body(0.35, 0.3, -0.9, 0.35),
       "prone": hp.Body(0.9, 0.3, -0.9, -0.4)}

#: The table's columns this module fills.
COLUMNS = {"other": "s", "weapon": "s", "reason": "s", "fromX": "f", "fromY": "f", "fromZ": "f",
           **hp.COLUMNS, "missLevel": "f"}

Point = tuple[float, float, float]


# ------------------------------------------------------------------ the calls


def vector(b: BitReader) -> list[float]:
    """A quantized vector as the shots' calls write it: its integers as they are, or three floats or doubles."""
    info = b.serialized_int(1 << 7)
    n = info & 63
    if n:
        sign = 1 << (n - 1)
        return [float((b.bits(n) ^ sign) - sign) for _ in range(3)]
    return [b.f64() for _ in range(3)] if info >> 6 else [b.f32() for _ in range(3)]


def elements(b: BitReader) -> list[dict[int, BitReader]] | None:
    """A replicated array's elements, each its fields by handle; None where the bits are no array filled exactly."""
    out: list[dict[int, BitReader]] = []
    try:
        n = b.packed()
        while i := b.packed():
            if i != len(out) + 1:
                return None
            fields: dict[int, BitReader] = {}
            while h := b.packed():
                fields[h] = b.window(b.packed())
            out.append(fields)
    except ReadError:
        return None
    return out if len(out) == n and not b.left() else None


def hit_results(b: BitReader, name: Callable[[int], str], person: Callable[[int], bool]) -> list[dict[str, Any]] | None:
    """
    `HitResultsZeroBased`: what a shot met, in order - `at` (cm), whether it `stops` there, the `surface` and `object`
    met, and `persons`: the GUIDs an element on a person may mean, `bones` the bone struck by GUID. None where it does
    not read.
    """
    out = []
    for fields in elements(b) or ():
        if len(fields) != 1:
            return None
        ((_, e),) = fields.items()
        start = e.pos
        try:
            stops = e.bits(8) in STOPPED
            e.pos = start + (9 if stops else 3)
            at = vector(e)
            hit: dict[str, Any] = {"at": at if stops else [v / 10 for v in at], "stops": stops}
        except ReadError:
            return None
        after = e.pos
        try:
            if not stops:
                e.bits(BETWEEN)
                e.bits(9)
                vector(e)
            e.bits(48)
            vector(e)
            vector(e)
            surface, thing = name(e.packed()), name(e.packed())
            if surface.startswith("PhysMat"):
                hit["surface"], hit["object"] = surface, thing
        except ReadError:
            pass
        who, bones = _persons(e, after, name, person)
        if who:
            hit["persons"] = who
        if bones:
            hit["bones"] = bones
        if not _place(hit["at"]):
            return None
        out.append(hit)
    return out or None


def _place(at: Sequence[float]) -> bool:
    return all(math.isfinite(v) and abs(v) < WORLD for v in at)


def _persons(e: BitReader, start: int, name: Callable[[int], str], person: Callable[[int], bool]
             ) -> tuple[list[int], dict[int, str]]:
    """
    Every person's GUID in the bits that a person's mesh follows, the last first; and the bone behind the mesh, where
    its name ends the element as it should.
    """
    out: list[int] = []
    bones: dict[int, str] = {}
    for at in range(start, e.end - 15):
        e.pos = at
        try:
            g = e.packed()
            if not (g and person(g) and name(e.packed()) == PERSON_MESH):
                continue
            if g not in out:
                out.append(g)
            bone = e.fname()
            if not e.left() and bone and not bone.startswith("#"):
                bones[g] = bone
        except ReadError:
            continue
    return out[::-1], bones


def byte_array(b: BitReader) -> bytes | None:
    """An array of bytes, each an element of its own."""
    found = elements(b)
    if not found or any(len(f) != 1 for f in found):
        return None
    raw = [next(iter(f.values())) for f in found]
    return bytes(r.u8() for r in raw) if all(r.left() == 8 for r in raw) else None


def bot_shot(raw: bytes) -> tuple[Point, Point] | None:
    """A bot's `MulticastFire` bytes: the muzzle (cm) and the direction; None for a grenade's or anything else."""
    if len(raw) != 33:
        return None
    b = BitReader(int.from_bytes(raw, "little"), len(raw) * 8)
    b.bit()
    at = tuple(b.f64() for _ in range(3))
    if not _place(at) or min(abs(at[0]), abs(at[1])) < 1e-6:
        return None
    pitch, yaw, _roll = (math.radians(b.u16() * 360.0 / 65536.0) if b.bit() else 0.0 for _ in range(3))
    if b.rest()[0]:
        return None  # nothing follows the angles
    return at, (math.cos(yaw) * math.cos(pitch), math.sin(yaw) * math.cos(pitch), math.sin(pitch))  # type: ignore[return-value]


def impact(b: BitReader, name: Callable[[int], str]) -> dict[str, Any] | None:
    """`MulticastOnImpact`'s `Hit`: an engine hit result - the place (from the struck object's origin, cm), what was struck."""
    try:
        flags = b.bits(8)
        b.f32()
        at = vector(b)
        b.bits(48)
        if not flags & 4:
            vector(b)
        if not flags & 8:
            b.bits(48)
        vector(b)
        vector(b)
        surface, guid = name(b.packed()), b.packed()
    except ReadError:
        return None
    if not surface.startswith("PhysMat") or not _place(at):
        return None
    return {"from": at, "surface": surface, "object": name(guid), "guid": guid}


def grounds(landed: Iterable[tuple[Hashable, Sequence[float], Sequence[float], Sequence[float]]]) -> dict[Hashable, np.ndarray]:
    """
    Where the objects' origins are that the numbered shots' ends count from: each landing (the object, its place from that
    origin, the launch and its direction) says the origin lies on a line; three or more that agree to 1.5 m fix it.
    """
    per: dict[Hashable, list[tuple[np.ndarray, np.ndarray, np.ndarray]]] = {}
    for key, at, start, way in landed:
        d = np.asarray(way, float)
        per.setdefault(key, []).append((np.asarray(at, float), np.asarray(start, float), d / (np.linalg.norm(d) or 1.0)))
    out = {}
    for key, all_ in per.items():
        if len(all_) < 3:
            continue
        across = [np.eye(3) - np.outer(d, d) for _, _, d in all_]
        total = sum(across)
        if np.linalg.eigvalsh(total)[0] < 0.02 * len(all_):
            continue  # all from the same side: the lines do not cross
        origin = np.linalg.solve(total, sum(p @ (start - at) for p, (at, start, _) in zip(across, all_)))
        off = [float(np.linalg.norm(p @ (origin + at - start))) for p, (at, start, _) in zip(across, all_)]
        ahead = all(float((origin + at - start) @ d) > 0 for at, start, d in all_)
        if ahead and max(off) <= 150.0:
            out[key] = origin
    return out


# ------------------------------------------------------------------ the shots


@dataclass
class Fired:
    """One shot, in the demo's centimetres."""

    t: float
    shooter: Hashable
    team: int | None
    start: Point
    way: Point | None
    #: Where it ended; None where the demo does not say.
    end: Point | None = None
    #: Whom it struck.
    struck: set[int] = field(default_factory=set)
    #: Its end was worked out (`grounds`).
    calc: bool = False
    #: A rocket, a shell, a launched grenade: near is further.
    blast: bool = False
    #: Whom its line runs through where its end is not recorded (`near_misses` finds it).
    through: Hashable = None
    #: When the game reported it as hitting somebody (`hurt.whose`): (who, when).
    reported: list[tuple[Hashable, float]] = field(default_factory=list)


@dataclass
class Person:
    """A person on foot while they are the same one's: their samples (time, x, y, z cm, yaw), their stance, their end."""

    guid: int
    team: int | None
    bot: bool
    time: list[float]
    at: list[tuple[float, float, float, float]]
    stance: list[str]
    until: float
    #: While they were down (wounded, until revived): from, to.
    down: list[tuple[float, float]] = field(default_factory=list)
    #: When their health fell.
    hurt: list[float] = field(default_factory=list)

    def index(self, t: float) -> int | None:
        i = bisect.bisect_right(self.time, t) - 1
        return i if i >= 0 and t < self.until and not any(a <= t < b for a, b in self.down) else None

    def body(self, t: float) -> hp.Body | None:
        i = self.index(t)
        s = self.stance[i] if i is not None else ""
        return (BOT if self.bot else PLAYER).get(s or "stand") if i is not None else None

    def pose(self, t: float) -> hp.Pose | None:
        i = self.index(t)
        if i is None:
            return None
        x, y, z, yaw = self.at[i]
        if i + 1 < len(self.time) and self.time[i + 1] - self.time[i] < STEP:
            k = (t - self.time[i]) / max(self.time[i + 1] - self.time[i], 1e-6)
            nx, ny, nz, _ = self.at[i + 1]
            x, y, z = x + (nx - x) * k, y + (ny - y) * k, z + (nz - z) * k
        return hp.Pose(*up((x, y, z)), yaw)


def up(p: Sequence[float]) -> Point:
    """The demo's place (x forward, y right, z up; cm) as metres east, north, up."""
    return p[1] / 100, p[0] / 100, p[2] / 100


def back(p: Sequence[float]) -> Point:
    """... and back."""
    return p[1] * 100, p[0] * 100, p[2] * 100


def struck_by(results: list[dict[str, Any]], persons: dict[int, list[Person]], t: float) -> list[tuple[int, Point]]:
    """The persons a shot struck: named by an element, and standing at its point then; with that point."""
    out: list[tuple[int, Point]] = []
    for h in results:
        for g in h.get("persons", ()):
            poses = [q for p in persons.get(g, ()) for q in (p.pose(t), p.pose(t - 0.15)) if q is not None]
            if any(math.dist(up(h["at"]), q[:3]) * 100 <= STRUCK for q in poses):
                if all(g != o for o, _ in out):
                    out.append((g, tuple(h["at"])))  # type: ignore[arg-type]
                break
    return out


def way(f: Fired, reach: float = REACH) -> list[tuple[float, float, float, float]] | None:
    """A shot's way as straight pieces, metres east, north, up: to its recorded end, or `reach` along its direction."""
    a = up(f.start)
    if f.end is not None:
        b = up(f.end)
        far = math.hypot(b[0] - a[0], b[1] - a[1])
        n = min(PIECES, max(1, math.ceil(far / PIECE)))
        bend = FALL * max(0.0, far - LEVEL) ** 2
        return [(f.t, *(a[k] + (b[k] - a[k]) * i / n for k in (0, 1)), a[2] + (b[2] - a[2]) * i / n + bend * i / n * (1 - i / n))
                for i in range(n + 1)]
    if f.way is None:
        return None
    d = up(f.way)
    size = math.sqrt(sum(v * v for v in d)) or 1.0
    n = min(PIECES, max(1, math.ceil(reach / PIECE)))
    out = []
    for i in range(n + 1):
        s = reach * i / n
        out.append((f.t, a[0] + d[0] / size * s, a[1] + d[1] / size * s, a[2] + d[2] / size * s - FALL * max(0.0, s - LEVEL) ** 2))
    return out


class Walked:
    """Where anybody was during the match, in cells: ground without walls."""

    def __init__(self, persons: dict[int, list[Person]]):
        cells: set[tuple[int, int, int]] = set()
        for p in (p for ps in persons.values() for p in ps):
            at = np.array([up(q[:3]) for q in p.at], dtype=float).reshape(-1, 3)
            for i, a in enumerate(at):
                cells.add(self._cell(a))
                if i + 1 < len(at) and p.time[i + 1] - p.time[i] < STEP:
                    n = int(np.linalg.norm(at[i + 1] - a) / (CELL * 0.6)) + 1
                    cells.update(self._cell(a + (at[i + 1] - a) * k / n) for k in range(1, n))
        self.wide = {(x + i, y + j, z + k) for x, y, z in cells for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (0, 1, 2)}

    @staticmethod
    def _cell(a: Sequence[float]) -> tuple[int, int, int]:
        return math.floor(a[0] / CELL), math.floor(a[1] / CELL), math.floor(a[2] / STOREY)

    def under(self, w: list[tuple[float, float, float, float]], far: float) -> bool:
        """Whether the way, as far as `far` metres along, runs over walked ground without a gap."""
        done = 0.0
        want = 1.0
        for a, b in zip(w, w[1:]):
            size = math.dist(a[1:], b[1:])
            while want < min(done + size, far - 0.5):
                s = (want - done) / size
                if self._cell([a[k] + (b[k] - a[k]) * s for k in (1, 2, 3)]) not in self.wide:
                    return False
                want += CELL
            done += size
        return True


def pointed_at(w: list[tuple[float, float, float, float]], targets: list[tuple[int, hp.Body, Callable]]) -> tuple[int, float, float] | None:
    """Whom a shot of no known end pointed at most nearly: their GUID, how far along its way they are, and its gap to them."""
    best = None
    start = w[0][1:]
    for guid, body, pose in targets:
        p = pose(w[0][0])
        if p is None:
            continue
        frame = hp.frame_of(p.head)
        for a, b in zip(w, w[1:]):
            s, gap, _ = hp.nearest(body, *(hp.in_frame(frame, *(q[k + 1] - p[k] for k in range(3))) for q in (a, b)))
            along = math.dist(start, [a[k] + (b[k] - a[k]) * s for k in (1, 2, 3)])
            off = math.degrees(math.atan2(gap, along))
            if along > 0.5 and (off <= POINTED or gap <= LIMITS.near) and (best is None or (off, along) < best[:2]):
                best = (off, along, guid, gap)
    return best and (best[2], best[1], best[3])


def near_misses(shots: Iterable[Fired], persons: dict[int, list[Person]]) -> tuple[list[tuple[Fired, hp.Found]], dict[str, Any]]:
    """Whom each shot narrowly missed (never its own side, nor anyone whose side is not known), and what was counted."""
    passer = hp.Passer(LIMITS)
    made: list[tuple[Fired, hp.Found]] = []
    count: Counter = Counter()
    everyone = sorted((p for ps in persons.values() for p in ps), key=lambda p: p.time[0])
    starts = [p.time[0] for p in everyone]
    walked = Walked(persons)
    #: Shots of no known end: each with its way, the others near it, whom it pointed at, how far off and how near.
    unknown: list[tuple[Fired, list, list, int, float, float]] = []
    for f in shots:
        lim = BLAST if f.blast else LIMITS
        count["shots"] += 1
        count["ends" if f.end is not None else "endUnknown"] += 1
        w = way(f)
        if w is None:
            continue
        if f.team is None:
            count["sideUnknown"] += 1
            continue
        a, b = w[0][1:], w[-1][1:]
        targets = []
        for p in everyone[: bisect.bisect_right(starts, f.t)]:
            if p.until <= f.t or p.team is None or p.team == f.team:
                continue
            i = p.index(f.t)
            if i is None or _off(a, b, up(p.at[i][:3])) > max(lim.far, 5.0) + 5:
                continue
            body = p.body(f.t)
            if body is not None:
                targets.append((p.guid, body, p.pose))
        if f.end is None:
            found = pointed_at(w, targets)
            if found is None:
                count["atNobody"] += 1
                continue
            unknown.append((f, w, targets, *found))
            if found[2] <= 1e-6:
                count["through"] += 1  # it struck them, or something before them: the demo does not say
                f.through = found[0]
            continue
        made += [(f, x) for x in passer.shot(f.shooter, w, targets, True, hit=f.struck, limits=lim)]
    # The ways somebody was wounded along.
    open_: dict[tuple[Hashable, int], list[float]] = {}
    for f, _, _, aimed, _, gap in unknown:
        if gap <= NEAR_ACCURACY and any(-0.05 < t - f.t < WOUNDED for p in persons[aimed] for t in p.hurt):
            open_.setdefault((f.shooter, aimed), []).append(f.t)
    for f, w, targets, aimed, along, gap in unknown:
        if gap > LIMITS.far:
            continue
        if not any(abs(t - f.t) <= OPEN for t in open_.get((f.shooter, aimed), ())) and not walked.under(w, along):
            count["wayUnknown"] += 1
            continue
        hit = {aimed} if f.through is not None else ()
        made += [(f, x) for x in passer.shot(f.shooter, way(f, along + PAST), targets, False, hit=hit, target=aimed)]
    passer.bursts()
    return made, {
        "shots": count["shots"], "ends": count["ends"], "endUnknown": count["endUnknown"], "sideUnknown": count["sideUnknown"],
        "atNobody": count["atNobody"], "through": count["through"],
        "wayUnknown": count["wayUnknown"],
        "nearMisses": len(made), "situations": len({x.burst for _, x in made}), "calculated": sum(1 for f, _ in made if f.end is None or f.calc),
        "nearKinds": dict(sorted(passer.counts.items())), "near": LIMITS.near, "nearLimit": LIMITS.far,
        "nearAccuracy": NEAR_ACCURACY, "walls": False,
    }


def killers(shots: Iterable[Fired], fallen: Iterable[tuple[Hashable, float]]) -> dict[tuple[Hashable, float], Fired]:
    """
    Who brought somebody down, where the demo holds it: a shot recorded as striking them within `SAME` of the moment they
    fell, by one shooter only, and no other shot of unknown end whose line ran through them just then. (person, time) of
    those fallen, to the shot. Of the 20 persons players' shots struck in one demo, 18 died in that very moment. The
    shot the game's own report of that moment belongs to (`reported`) goes before all of this.
    """
    struck: dict[Hashable, list[Fired]] = {}
    other: dict[Hashable, list[Fired]] = {}
    for f in shots:
        for g in f.struck:
            struck.setdefault(g, []).append(f)
        if f.through is not None:
            other.setdefault(f.through, []).append(f)
    told = {(g, t): f for f in shots for g, t in f.reported}
    out = {}
    for g, t in fallen:
        if (g, t) in told:
            out[g, t] = told[g, t]
            continue
        by = [f for f in struck.get(g, ()) if abs(t - f.t) <= SAME]
        if by and len({f.shooter for f in by}) == 1 and not any(-SAME <= t - f.t <= DOUBT for f in other.get(g, ())):
            out[g, t] = min(by, key=lambda f: abs(t - f.t))
    return out


def _off(a: Point, b: Point, p: Point) -> float:
    """How far a point lies from the straight line between two."""
    d = [b[k] - a[k] for k in range(3)]
    n = sum(v * v for v in d)
    s = min(1.0, max(0.0, sum((p[k] - a[k]) * d[k] for k in range(3)) / n)) if n else 0.0
    return math.sqrt(sum((a[k] + d[k] * s - p[k]) ** 2 for k in range(3)))
