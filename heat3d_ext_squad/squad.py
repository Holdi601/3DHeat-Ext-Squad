"""
What a Squad server demo says about the match: who played, on which team and
in which squad, and where each of them was.

The engine part (`stream.py`, `movement.py`) gives actors and named
properties. Squad's part is which classes and properties carry what, read off
the replay's own net field exports (class and property names) and checked on
real v10.3.1 demos:

- `/Script/Squad.SQPlayerState`: `PlayerNamePrivate` (the name, an FString),
  `TeamState` and `SquadState` (references to those actors), `CurrentPawn`
  (what the player controls right now: their soldier, a vehicle, or a seat
  pawn of a vehicle), `Soldier`.
- `/Script/Squad.SQTeamState`: the team number (a 32-bit integer the replay
  names by the engine's hardcoded name 253, `ID`-like) and `FactionSetupId`
  (an FName such as `FSTemplate_ABC`).
- `/Script/Squad.SQSquadState`: the squad number (the same hardcoded name)
  and `TeamId`.
- Soldiers are the blueprints under `/Game/Blueprints/Soldiers/`; their
  `PlayerState` points back at the player.
- A seat pawn's `Owner` (or `AttachParent`) is the vehicle it sits in.
- Positions are each actor's `ReplicatedMovement`.

A player's track is then: for each stretch of time their `CurrentPawn` stays
the same, the movement of that pawn - or of the vehicle the pawn sits in.
Helicopters replicate their movement through their own component in another
format, which is not decoded; a player in a helicopter has no rows for that
time.

Every other replicated property the stream names is kept too (`Match.props`),
decoded as far as its bits say what it is (`decode`): a flag, a number, a
string, a name, else its bits in hex. Some are read for the table: a
soldier's `RemoteViewPitch` (where it looks up and down), an actor's
`Health`, a player's `CurrentSeat`; and every damageable actor's spawn and
removal (vehicles, deployables, emplacements) is an event.
"""

from __future__ import annotations

import bisect
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from . import aim, hurt, influence
from .bits import BitReader, ReadError
from .container import ReplayFile, read
from .movement import helicopter_movement, rep_movement
from .keep import Keeper, keep_container
from .stream import Actor, Group, Stats, Stream
from .stream import _leaf as path_leaf

#: The engine's hardcoded FName that SQTeamState and SQSquadState use for their number.
NUMBER_NAMES = ("#name253", "ID", "Id", "TeamId")

WANTED = {
    "ReplicatedMovement",
    "PlayerNamePrivate", "TeamState", "SquadState", "CurrentPawn", "Soldier", "PlayerState",
    "FactionSetupId", "TeamId", "#name253", "Owner", "AttachParent", "SquadName", "ServerName",
}

#: Properties that are replication bookkeeping, not the game: counted, not kept.
NOISE = {"ReplayLastTransformUpdateTimeStamp", "ReplicatedMovement"}

#: How the names of properties and parameters that hold an object (a packed net GUID) end. A player's
#: `CurrentSeat` read so is, at every change, the seat the soldier's `MulticastUpdateCurrentSeat` call names.
OBJECT_WORDS = ("Class", "State", "Seat", "Pawn", "Actor", "Instigator", "Causer", "Owner", "Controller", "Target",
                "Vehicle", "Weapon", "Soldier", "Parent")

#: Properties whose 32 or 64 bits are a floating-point number, by a word in their name; other 32-bit ones are
#: integers. `Input`: a vehicle's throttle, brake and handbrake read so lie in 0..1, its steering in -1..1, in
#: every update of the demos read.
FLOAT_WORDS = ("Health", "Time", "Rate", "Multiplier", "Duration", "Seconds", "Thrust", "Scale", "Distance",
               "Speed", "Interval", "Radius", "Damage", "Percent", "Progress", "Ratio", "Stamina", "Input")

#: What the demo's first frames send was so before it began, seconds.
BEGINS = 1.0
#: A soldier's health is gone below this: dead, not wounded (a soldier who gives up or bleeds out is set to -300).
DEAD_BELOW = -100.0

#: Properties holding a person's online ids: never written into the table or the match document, nor decoded
#: into the sidecar (whose bits hold them, as the demo does).
IDS = {"UniqueID", "OnlineUserId", "SquadCreatorSteamID", "SteamID", "EOSID"}

#: An actor that can be damaged or built: its spawn and removal are events.
DAMAGEABLE = {"Health", "bCanBeDamaged", "BuildState", "bRequiresFOB"}


def decode(name: str, b: BitReader) -> Any:
    """
    A replicated property's value, as far as its bits say: one bit a flag; an
    object (its net GUID) when its name ends as a reference's does and its
    bits are one packed GUID; a string when a length and that many bytes fill
    it exactly; a name when it reads as one exactly; 8, 16, 32 or 64 bits a
    number (a float when its name says so); else the bits as hex.
    """
    n = b.left()
    if n == 1:
        return bool(b.bit())
    start = b.pos
    if n % 8 == 0 and n <= 40 and name.endswith(OBJECT_WORDS):
        try:
            g = b.packed()
            if b.at_end():
                return {"guid": g}
        except ReadError:
            pass
        b.pos = start
    if n == 32 and not b.value >> b.pos & 0xFFFFFFFF:
        # 32 zero bits would read as an empty string: a number's zero (the health of somebody just killed).
        if name.endswith("ID"):
            return b.i32()
        if any(w in name for w in FLOAT_WORDS):
            return b.f32()
    if n >= 32:
        try:
            v = b.fstring()
            if b.at_end():
                return v
        except ReadError:
            pass
        b.pos = start
    if n >= 33:
        # A soft reference to an asset: one bit, then its content path (a bot's `BP_SQRoleSettings_...`).
        try:
            b.bit()
            v = b.fstring()
            if b.at_end() and v.startswith("/"):
                return v
        except ReadError:
            pass
        b.pos = start
    if n not in (8, 16, 32, 64):
        try:
            v = b.fname()
            if b.at_end():
                return v
        except ReadError:
            pass
        b.pos = start
    floaty = any(w in name for w in FLOAT_WORDS) and not name.endswith("ID")
    if n == 8:
        return b.u8()
    if n == 16:
        return b.u16()
    if n == 32:
        return round(b.f32(), 6) if floaty else b.i32()
    if n == 64:
        return b.f64() if floaty or "Double" in name else b.u64()
    value, count = b.rest()
    raw = value.to_bytes((count + 7) // 8, "little")
    out: dict[str, Any] = {"bits": count, "hex": raw.hex()} if count <= 4096 else {"bits": count}
    texts = _texts(raw)
    if texts:
        out["text"] = texts
    return out


def _texts(raw: bytes) -> list[str]:
    """The strings inside a structure's bytes: a 32-bit length, then that many bytes ending in a zero, printable."""
    out = []
    i = 0
    while i + 5 <= len(raw):
        n = int.from_bytes(raw[i : i + 4], "little")
        if 2 <= n <= 512 and i + 4 + n <= len(raw) and raw[i + 4 + n - 1] == 0:
            text = raw[i + 4 : i + 4 + n - 1]
            if text and all(32 <= c < 127 for c in text):
                out.append(text.decode("ascii"))
                i += 4 + n
                continue
        i += 1
    return out


#: Words in a remote call parameter's name that make 192 bits a vector of three doubles (FVector).
VECTOR_WORDS = ("Location", "Origin", "Impulse", "Velocity", "Position", "Dir", "Normal", "Offset", "Vector", "Point")
#: ... and 48 bits a unit vector (FVector_NetQuantizeNormal: three 16-bit fixed-point numbers).
DIRECTION_WORDS = ("Dir", "Normal")


def decode_param(name: str, b: BitReader, stream: Stream | None = None) -> Any:
    """
    A remote call's parameter: a vector where its name and size say so (192
    bits three doubles; 48 bits a unit vector; else a quantized vector that
    reads exactly, as its integers and whether they are scaled), an object
    where its name says so and its bits are one packed net GUID, else as
    `decode` reads a property.
    """
    n = b.left()
    start = b.pos
    if name.endswith("ProjectileId") and n == 64:
        return b.u64()  # a number that may read as a string by chance
    if name in SHOT_PARAMS and stream is not None:
        value = _shot_param(name, BitReader(b.value, b.end, b.pos), stream)
        if value is not None:
            return value
    vectorish = any(w in name for w in VECTOR_WORDS)
    try:
        if vectorish and n == 192:
            return [b.f64(), b.f64(), b.f64()]
        if n == 48 and any(w in name for w in DIRECTION_WORDS):
            return [round((b.bits(16) - 32768) / 32767, 5) for _ in range(3)]
        if vectorish and 7 < n < 192:
            info = b.serialized_int(1 << 7)
            bits = info & 63
            if bits:
                sign = 1 << (bits - 1)
                xyz = [((b.bits(bits) ^ sign) - sign) for _ in range(3)]
                if b.at_end():
                    return {"quantized": xyz, "scaled": bool(info >> 6)}
    except ReadError:
        pass
    b.pos = start
    if n % 8 == 0 and 8 <= n <= 40 and name.endswith(OBJECT_WORDS):
        return object_ref(b, stream)
    return decode(name, b)


#: Parameters of the shots' calls that `aim.py` reads.
SHOT_PARAMS = ("HitResultsZeroBased", "Bytes", "Hit")


def _shot_param(name: str, b: BitReader, stream: Stream) -> Any:
    """What a shot met, a bot's shot, or a numbered shot's landing, as `aim.py` reads them; None where it does not."""
    if name == "Bytes":
        raw = aim.byte_array(b)
        return {"bytes": raw.hex()} if raw else None

    def called(g: int) -> str:
        a = stream.actors.get(g)
        return class_name(a.path) if a is not None else path_leaf(stream.guid_paths.get(g, ""))

    if name == "Hit":
        return aim.impact(b, called)
    found = aim.hit_results(b, called, lambda g: g in stream.actors and is_soldier(class_name(stream.actors[g].path)))
    return {"hits": found} if found else None


def object_ref(b: BitReader, stream: Stream | None = None) -> Any:
    """An object reference: its packed net GUID, with its class or path where the stream knows it."""
    start = b.pos
    try:
        g = b.packed()
        if b.at_end():
            out: dict[str, Any] = {"guid": g}
            a = stream.actors.get(g) if stream else None
            if a is not None:
                out["class"] = class_name(a.path)
            elif stream is not None and g in stream.guid_paths:
                out["path"] = stream.guid_paths[g]
            return out
    except ReadError:
        pass
    b.pos = start
    return decode("", b)


@dataclass
class Shot:
    t: float
    weapon: int  # the weapon, or for a hit the vehicle hit
    function: str
    origin: tuple[float, float, float]
    direction: tuple[float, float, float] | None
    kind: str = "fire"
    detail: str = ""
    #: What it met, in order (`aim.hit_results`); the last one is where it ended.
    results: list[dict] = field(default_factory=list)
    #: Its number, for a rocket or shell whose landing comes later (`MulticastOnImpact`).
    number: int | None = None
    #: Its landing: the object struck and the place from that object's origin (`aim.impact`).
    landing: dict | None = None


def _vec(v: Any) -> tuple[float, float, float] | None:
    if isinstance(v, list) and len(v) == 3 and all(isinstance(x, (int, float)) for x in v):
        return float(v[0]), float(v[1]), float(v[2])
    return None


def _matched(sh: Shot, fired) -> Shot | None:
    """The shot already placed that an effects call repeats: same weapon, same direction, within a second."""
    if not sh.direction:
        return None
    return next((f for f in fired if abs(f.t - sh.t) < 1.0 and f.direction
                 and max(abs(a - b) for a, b in zip(f.direction, sh.direction)) < 1e-4), None)


def shot_of(t: float, actor: int, function: str, params: dict) -> Shot | None:
    """
    A remote call that places a shot or a hit:

    - `MulticastFireProjectile(WithId)`: `OriginZeroBased`, three doubles, and
      `ShootDir`, a unit vector;
    - `MulticastFireMultipleProjectileEffects`: `Origin`, quantized in tenths
      (divided by 10 it is the `OriginZeroBased` of the matching
      `MulticastFireProjectile`), and `ShootDir`;
    - `MulticastPlayDamageEffects` on a vehicle: `ImpactLocationZeroBased`,
      and the `DamageTypeClass`;
    - `MulticastFire`, a bot's: its muzzle and direction in `Bytes` (`aim.bot_shot`).
    """
    if function == "MulticastFire":
        raw = params.get("Bytes")
        shot = aim.bot_shot(bytes.fromhex(raw["bytes"])) if isinstance(raw, dict) and "bytes" in raw else None
        return Shot(t, actor, function, *shot) if shot else None
    if function in ("MulticastFireProjectile", "MulticastFireProjectileWithId"):
        o, d = _vec(params.get("OriginZeroBased")), _vec(params.get("ShootDir"))
        number = params.get("UniqueProjectileId")
        return Shot(t, actor, function, o, d, number=number if isinstance(number, int) else None) if o else None
    if function == "MulticastFireMultipleProjectileEffects":
        q = params.get("Origin")
        if isinstance(q, dict) and q.get("scaled") and _vec(q.get("quantized")):
            o = tuple(x / 10.0 for x in q["quantized"])
            met = params.get("HitResultsZeroBased")
            return Shot(t, actor, function, o, _vec(params.get("ShootDir")),
                        results=met["hits"] if isinstance(met, dict) and "hits" in met else [])
        return None
    if function == "MulticastPlayDamageEffects":
        o = _vec(params.get("ImpactLocationZeroBased"))
        dmg = params.get("DamageTypeClass")
        detail = ""
        if isinstance(dmg, dict):
            detail = class_name(dmg.get("path", "")) or dmg.get("class", "") or ""
        return Shot(t, actor, function, o, None, "hit", detail) if o else None
    return None


@dataclass
class Player:
    guid: int
    name: str = ""
    teams: list[tuple[float, int]] = field(default_factory=list)  # (time, TeamState)
    squads: list[tuple[float, int]] = field(default_factory=list)  # (time, SquadState)
    pawns: list[tuple[float, int]] = field(default_factory=list)  # (time, CurrentPawn)


@dataclass
class Team:
    number: int | None = None
    faction: str = ""


@dataclass
class SquadUnit:
    number: int | None = None
    team: int | None = None


#: What hurt somebody, by a word in the game's damage type.
CAUSES = (("smallarms", "bullet"), ("fall", "fall"), ("fragmentation", "fragments"), ("heat", "explosion"),
          ("explosive", "explosion"), ("wounded", "bled out or gave up"))


def cause_of(damage_type: str) -> str:
    """The game's damage type in plain words, "" for one not known."""
    low = damage_type.lower()
    return next((said for word, said in CAUSES if word in low), "")


#: The engine's movement mode of a character falling or jumping (`MOVE_Falling`).
FALLING = 3
#: A bot's `Stance`.
STANCES = {0: "stand", 1: "crouch", 2: "prone"}
#: What `Match.posture` reads a stance from.
STANCE_PROPS = ("Stance", "bIsCrouched", "bIsProne", "bWounded")


@dataclass
class Sample:
    t: float
    x: float
    y: float
    z: float
    yaw: float
    speed: float


@dataclass
class Match:
    name: str
    replay: ReplayFile
    stats: Stats
    players: dict[int, Player]
    teams: dict[int, Team]
    squads: dict[int, SquadUnit]
    actors: dict[int, Actor]
    tracks: dict[int, list[Sample]]
    owner: dict[int, int]  # pawn -> the vehicle it sits in
    soldier_player: dict[int, list[tuple[float, int]]]  # soldier -> (time, PlayerState)
    movement_errors: int = 0
    #: Every other property, where it changed: guid -> property -> [(time, value)].
    props: dict[int, dict[str, list[tuple[float, Any]]]] = field(default_factory=dict)
    #: How often each class's properties were sent (the bookkeeping ones too): class -> property -> count.
    census: dict[str, dict[str, int]] = field(default_factory=dict)
    #: Every item the demo holds, kept for the sidecars and the self-check (None when parsed without).
    keeper: Keeper | None = None
    #: The stream, for its export tables and what it counted.
    stream: Stream | None = None
    #: Shots fired, from the weapons' remote calls.
    shots: list[Shot] = field(default_factory=list)
    #: Landings of numbered shots, from `MulticastOnImpact`: (time, number, `aim.impact`).
    landings: list[tuple[float, int, dict]] = field(default_factory=list)
    #: What `aim_rows` counted (`selfCheck.aim`).
    aim_check: dict[str, Any] = field(default_factory=dict)
    #: What helped or hindered (`influence_rows`, by `rows`): the side file's rows, none of the table's.
    influences: list[dict[str, Any]] = field(default_factory=list)
    #: What `influence_rows` counted, and what the demo does not hold (`selfCheck.influences`).
    influence_check: dict[str, Any] = field(default_factory=dict)
    #: The sidecar files `output.write` wrote.
    sidecars: list[str] = field(default_factory=list)
    #: Actors whose movement came through the helicopter movement component.
    helis: set[int] = field(default_factory=set)
    _heli_classes: set[str] | None = field(default=None, repr=False)

    def value_at(self, guid: int, prop: str, t: float) -> Any:
        """A property's value at time `t`: the last change by then, None before the first."""
        changes = self.props.get(guid, {}).get(prop)
        if not changes:
            return None
        i = bisect.bisect_right([c[0] for c in changes], t) - 1
        return changes[i][1] if i >= 0 else None

    def player_name(self, guid: int, t: float = float("inf")) -> str:
        """
        The name of the player an actor belongs to at time `t`: itself, its PlayerState, or its Owner's. A soldier's
        PlayerState turns to nothing when they die: then the last one it had.
        """
        seen: set[int] = set()
        while guid and guid not in seen:
            seen.add(guid)
            if guid in self.players and self.players[guid].name:
                return self.players[guid].name
            had = [(at, v.get("guid") if isinstance(v, dict) else v) for at, v in self.props.get(guid, {}).get("PlayerState", [])]
            had = [(at, ps) for at, ps in had if isinstance(ps, int) and ps in self.players]
            if had:
                return self.players[next((ps for at, ps in reversed(had) if at <= t), had[0][1])].name
            guid = self.owner.get(guid) or 0
        return ""

    def events(self) -> list[dict[str, Any]]:
        """
        Every damageable actor's spawn and removal (vehicles, deployables,
        emplacements, ammo crates), at its place; and every seat a player took.
        """
        out: list[dict[str, Any]] = []
        for guid, a in self.actors.items():
            names = self.props.get(guid, {})
            if not (DAMAGEABLE & set(names)) or is_soldier(class_name(a.path)) or a.location is None:
                continue
            kind = class_name(a.path)
            track = self.tracks.get(guid)
            # Whose it is; an actor nobody owns (a vehicle at its spawn, a crate) goes under its own class.
            who = self.player_name(guid) or kind
            yaw = a.rotation[1] if a.rotation else 0.0
            spawn = Sample(a.opened, a.location.x, a.location.y, a.location.z, yaw, 0.0)
            out.append(_row(spawn, who, None, None, "spawn", kind, kind, health=self.value_at(guid, "Health", a.opened),
                            entity=guid))
            if a.closed is not None:
                last = track[-1] if track else spawn
                end = Sample(a.closed, last.x, last.y, last.z, last.yaw, 0.0)
                out.append(_row(end, who, None, None, "removed", kind, kind,
                                health=self.value_at(guid, "Health", a.closed), entity=guid, detail=a.close_reason or ""))
            # Its health: each fall a "damaged" row where it was, the first at or below 0 "destroyed".
            times = [x.t for x in track] if track else []
            before = None
            for t, health in names.get("Health", []):
                if not isinstance(health, (int, float)) or isinstance(health, bool):
                    continue
                if before is not None and health < before or health <= 0:
                    i = bisect.bisect_right(times, t) - 1
                    at = track[i] if track and i >= 0 else spawn
                    here = Sample(t, at.x, at.y, at.z, at.yaw, 0.0)
                    out.append(_row(here, who, None, None, "destroyed" if health <= 0 else "damaged", kind, kind,
                                    health=health, entity=guid))
                    if health <= 0:
                        break
                before = health
        rows_by = {}
        for p in self.players.values():
            seats = self.props.get(p.guid, {}).get("CurrentSeat", [])
            for t, seat in seats:
                # The seat is a component of the vehicle (or of a seat pawn on it): its object, sent on that actor.
                seat = seat.get("guid") if isinstance(seat, dict) else seat
                if not isinstance(seat, int) or isinstance(seat, bool) or not seat:
                    continue
                holder = self.stream.subobjects.get(seat, seat) if self.stream else seat
                vehicle = holder if holder in self.tracks else self.owner.get(holder, holder)
                track = self.tracks.get(vehicle)
                if not track:
                    continue
                times = rows_by.setdefault(vehicle, [s.t for s in track])
                i = max(0, bisect.bisect_right(times, t) - 1)
                team, squad = self.team_of(p, t), self.squad_of(p, t)
                at = Sample(t, track[i].x, track[i].y, track[i].z, track[i].yaw, 0.0)
                out.append(_row(at, p.name or f"player {p.guid}", team, squad, "seat", self.kind(vehicle),
                                self.kind(holder), entity=vehicle))
        return out

    @property
    def level(self) -> str:
        h = self.replay.header
        return h.levels[0][0] if h and h.levels else ""

    @property
    def version(self) -> str:
        return self.replay.header.branch if self.replay.header else ""

    def team_of(self, p: Player, t: float = float("inf")) -> Team | None:
        """The player's team at time `t` (players change sides on some servers); the last one by default."""
        return self.teams.get(_at(p.teams, t))

    def squad_of(self, p: Player, t: float = float("inf")) -> SquadUnit | None:
        return self.squads.get(_at(p.squads, t))

    def kind(self, guid: int) -> str:
        a = self.actors.get(guid)
        return class_name(a.path) if a else ""

    def weapon_kind(self, guid: int) -> str:
        """A weapon's class; a bot's carries only `Weapon` and names the real one in the item it was given."""
        item = self.props.get(guid, {}).get("SQSoldierInventoryItem_C.EquipableItem")
        return class_name(item[-1][1]) if item and isinstance(item[-1][1], str) else self.kind(guid)

    def bot_team(self, guid: int) -> Team | None:
        """
        The side a bot fights on: the team whose faction its own `BP_SQFactionSetup_...` names, or, where both teams
        play the same one, the team of the number it carries (`#name241`; the two agree for every bot of a demo).
        """
        props = self.props.get(guid, {})
        if not is_bot(self.kind(guid)):
            return None
        for key, changes in props.items():
            if key.startswith("BP_SQFactionSetup") and isinstance(changes[-1][1], str):
                leaf = path_leaf(changes[-1][1])
                same = [t for t in self.teams.values() if t.faction and t.faction == leaf]
                if len(same) == 1:
                    return same[0]
        number = _small(props["#name241"][-1][1]) if "#name241" in props else None
        return next((t for t in self.teams.values() if number is not None and t.number == number), None)

    def type_of(self, guid: int) -> str:
        """What an actor is (`type_of` the function), a helicopter by its class having flown as one in this demo."""
        a = self.actors.get(guid)
        if a is None:
            return ""
        name = class_name(a.path)
        if self._heli_classes is None:
            self._heli_classes = {self.kind(g) for g in self.helis} - {""}
        return type_of(self.path_of(guid), name, name in self._heli_classes)

    def path_of(self, guid: int) -> str:
        """
        An actor's class by its full content path (`/Game/Vehicles/X/BP_Y.BP_Y_C`): its class's net field export
        group, else its archetype's package; else what the actor itself names (`Default__BP_Y_C`).
        """
        a = self.actors.get(guid)
        if a is None:
            return ""
        s = self.stream
        if s is not None and a.path:
            g = s.group_for(a.path)
            if g is not None and g.path.startswith("/"):
                return g.path
            outer = s.guid_outers.get(a.archetype) if a.archetype else None
            pkg = s.guid_paths.get(outer, "") if outer else ""
            if pkg.startswith("/"):
                return f"{pkg}.{path_leaf(a.path)}"
        return a.path

    def carrier(self, guid: int) -> int:
        """
        What carries a weapon: the first soldier, vehicle or emplacement up what it is attached to and owned by (a
        soldier's rifle; a turret's gun, on the turret, on its vehicle); the weapon itself when it is one of those,
        0 when nothing is. Every value its `AttachParent` and `Owner` took counts (a turret's owner turns to the
        controller of whoever sits in it): attached first.
        """
        seen: set[int] = set()
        todo = [guid]
        while todo:
            g = todo.pop(0)
            if not g or g in seen:
                continue
            seen.add(g)
            if self.type_of(g) in CARRIERS:
                return g
            todo += self._parents(g)
        return 0

    def _parents(self, guid: int) -> list[int]:
        out: list[int] = []
        props = self.props.get(guid, {})
        for prop in ("AttachParent", "Owner"):
            for _t, v in props.get(prop, []):
                g = v.get("guid") if isinstance(v, dict) else v
                if isinstance(g, int) and not isinstance(g, bool) and g in self.actors and g not in out:
                    out.append(g)
        o = self.owner.get(guid)
        if o and o not in out:
            out.append(o)
        return out

    def label(self, row: dict[str, Any]) -> None:
        """
        A row's `vehicle`, `type` and `role` (see `output.py`): of the actor it is about, for a shot of what
        carries the weapon; by its `pawn` where the row names no actor.
        """
        guid = int(row.get("entity", -1))
        if row.get("event") in ("fire", "impact"):
            guid = self.carrier(guid) if guid > 0 else 0
            kind = self.kind(guid) if guid else ""
            typ = self.type_of(guid) if guid else ""
        elif guid > 0 and guid in self.actors:
            kind, typ = self.kind(guid), self.type_of(guid)
        else:
            kind = row.get("pawn", "")
            typ = type_of("", kind)
        row["type"] = typ
        row["vehicle"] = kind if typ in NAMED_TYPES else ""
        row["role"] = (role_of(kind) or self.bot_role(guid)) if typ == "Soldier" else ""

    def bot_role(self, guid: int) -> str:
        """
        A bot's role (`role_of_setting`): the role settings asset its `BP_SQRoleSettings_...` property names
        (`/Game/Settings/Roles/ABC/ABC_AR_01.ABC_AR_01`); "" for anything else or a bot that names none.
        """
        if guid <= 0 or not is_bot(self.kind(guid)):
            return ""
        for key, changes in self.props.get(guid, {}).items():
            if "RoleSettings" in key:
                for _, v in reversed(changes):
                    if isinstance(v, str) and v:
                        return role_of_setting(v)
        return ""

    def rows(self) -> list[dict[str, Any]]:
        """Every position as a row: whose it was, on foot or in what."""
        out: list[dict[str, Any]] = []
        covered: set[int] = set()
        for p in self.players.values():
            who = p.name or f"player {p.guid}"
            spans = self._spans(p)
            for i, (start, pawn) in enumerate(spans):
                if not pawn:
                    continue
                end = spans[i + 1][0] if i + 1 < len(spans) else float("inf")
                target = pawn if pawn in self.tracks else self.owner.get(pawn, pawn)
                track = self.tracks.get(target)
                if not track:
                    continue
                if target == pawn and is_soldier(self.kind(pawn)):
                    covered.add(pawn)
                on_foot = is_soldier(self.kind(target))
                times = [s.t for s in track]
                team = self.team_of(p, start)
                squad = self.squad_of(p, start)
                for s in track[bisect.bisect_left(times, start) : bisect.bisect_left(times, end)]:
                    out.append(_row(s, who, team, squad, "position" if on_foot else "vehicle",
                                    self.kind(target), self.kind(pawn), pitch=self._pitch(target, s.t),
                                    health=self.value_at(target, "Health", s.t), entity=target,
                                    **(self.posture(target, s.t) if on_foot else {})))
        # Soldiers nobody was found to control (bots without a player state,
        # a recording that missed the link): kept, under their own name.
        for guid, track in self.tracks.items():
            if guid in covered or not is_soldier(self.kind(guid)):
                continue
            bot = is_bot(self.kind(guid))
            who = self._soldier_owner_name(guid) or (f"bot {guid}" if bot else f"soldier {guid}")
            p = next((pl for pl in self.players.values() if pl.name == who), None)
            t0 = track[0].t
            team = self.team_of(p, t0) if p else self.bot_team(guid)
            squad = self.squad_of(p, t0) if p else None
            for s in track:
                out.append(_row(s, who, team, squad, "position", self.kind(guid), self.kind(guid),
                                pitch=self._pitch(guid, s.t), health=self.value_at(guid, "Health", s.t), entity=guid,
                                **self.posture(guid, s.t)))
        walkers = [r for r in out if r["event"] == "position"]
        out += self.events()
        dead = self.casualties()
        out += dead
        shots = self.shot_rows()
        out += shots
        out += self.aim_rows(shots, walkers, dead)
        self.influences = self.influence_rows(walkers, dead)
        for r in (*out, *self.influences):
            self.label(r)
        out.sort(key=lambda r: (r["time"], r["player"]))
        return out

    def shot_rows(self) -> list[dict[str, Any]]:
        """
        Every shot a weapon's remote calls place (`fire`: where it left, the
        direction it went as yaw and pitch, the weapon as `pawn`, the call as
        `detail`), and every hit a vehicle's `MulticastPlayDamageEffects`
        places (`hit`: where, the damage type as `detail`). A weapon sends a
        shot twice, `MulticastFireProjectile` and a moment later
        `MulticastFireMultipleProjectileEffects` with the same direction; the
        second is a row only where no first one matches it (some weapons send
        only the second). A bot's shot (`MulticastFire`) is the bot's.
        """
        fired: dict[int, list[Shot]] = {}
        for sh in self.shots:
            if sh.kind == "fire" and not sh.function.endswith("Effects"):
                fired.setdefault(sh.weapon, []).append(sh)
        out = []
        for sh in self.shots:
            first = _matched(sh, fired.get(sh.weapon, ())) if sh.kind == "fire" and sh.function.endswith("Effects") else None
            if first is not None:
                first.results = first.results or sh.results
                continue
            kind = self.weapon_kind(sh.weapon)
            bot = self.carrier(sh.weapon) if sh.function == "MulticastFire" else 0
            p = self._occupant(sh.weapon, sh.t) if sh.kind == "fire" and not bot else None
            who = self.player_name(sh.weapon, sh.t) or (p.name if p else "") or (f"bot {bot}" if bot else kind)
            p = p or next((pl for pl in self.players.values() if pl.name == who), None)
            team = self.team_of(p, sh.t) if p else self.bot_team(bot) if bot else None
            squad = self.squad_of(p, sh.t) if p else None
            yaw = pitch = None
            if sh.direction:
                dx, dy, dz = sh.direction
                yaw = math.degrees(math.atan2(dy, dx))
                pitch = math.degrees(math.asin(max(-1.0, min(1.0, dz))))
            row = _row(Sample(sh.t, *sh.origin, yaw or 0.0, 0.0), who, team, squad, sh.kind, kind, "",
                       pitch=pitch, entity=sh.weapon, detail=sh.detail or sh.function)
            row["shot"] = sh  # for `aim_rows`, which takes it out
            out.append(row)
        return out

    def aim_rows(self, shots: list[dict[str, Any]], walkers: list[dict[str, Any]], dead: list[dict[str, Any]]
                 ) -> list[dict[str, Any]]:
        """
        What became of the shots (`aim.py`): `impact`, where one ended (the shooter's row; the surface and the object as
        `detail`, `reason` `hit` on a person or an actor that can be damaged, else `ground`); `hit`, a person struck
        (their row, the shooter as `other`); and `nearmiss`, a person of the other side it narrowly missed.
        """
        walked: dict[int, dict[tuple[str, int], list[dict[str, Any]]]] = {}
        for r in walkers:
            walked.setdefault(r["entity"], {}).setdefault((r["player"], r["team"]), []).append(r)
        gone: dict[int, float] = {}
        down: dict[int, list[tuple[float, float]]] = {}
        for r in sorted(dead, key=lambda r: r["time"]):
            spans = down.setdefault(r["entity"], [])
            if r["event"] == "death":
                gone.setdefault(r["entity"], r["time"])
            elif r["event"] == "wounded":
                spans.append((r["time"], math.inf))
            elif spans and spans[-1][1] == math.inf:  # revived: the same soldier is up again
                spans[-1] = (spans[-1][0], r["time"])
        persons: dict[int, list[aim.Person]] = {}
        for guid, stays in walked.items():
            closed = self.actors[guid].closed if guid in self.actors else None
            turns = sorted(stays.items(), key=lambda kv: kv[1][0]["time"])
            for i, ((_, team), rs) in enumerate(turns):
                rs.sort(key=lambda r: r["time"])
                until = [closed if closed is not None else math.inf, gone.get(guid, math.inf)]
                if i + 1 < len(turns):
                    until.append(turns[i + 1][1][0]["time"])
                persons.setdefault(guid, []).append(aim.Person(
                    guid, team if team > 0 else None, is_bot(rs[0]["pawn"]), [r["time"] for r in rs],
                    [(r["x"], r["y"], r["z"], r["yaw"]) for r in rs], [r["stance"] for r in rs], min(until),
                    down.get(guid, []), self._wounds(guid, rs[0]["time"])))
        landed = {number: hit for _, number, hit in self.landings}
        origins = aim.grounds((landed[sh.number]["guid"], landed[sh.number]["from"], sh.origin, sh.direction)
                              for sh in (r["shot"] for r in shots) if sh.number in landed and sh.direction)
        out: list[dict[str, Any]] = []
        fired: list[aim.Fired] = []
        rows: list[dict[str, Any]] = []
        met: list[tuple[dict[str, Any], Shot, aim.Fired, str, str, list[tuple[int, aim.Point]]]] = []
        for r in shots:
            sh: Shot = r.pop("shot")
            if sh.kind != "fire":
                continue
            f = aim.Fired(sh.t, r["player"], r["team"] if r["team"] > 0 else None, sh.origin, sh.direction, blast=bool(sh.number))
            surface = thing = ""
            if sh.results:
                last = sh.results[-1]
                f.end = tuple(last["at"])
                surface, thing = last.get("surface", ""), last.get("object", "")
            elif sh.number in landed:
                hit = landed[sh.number]
                surface, thing = hit["surface"], hit["object"]
                if hit["guid"] in origins:
                    f.end, f.calc = tuple(float(a + b) for a, b in zip(origins[hit["guid"]], hit["from"])), True
            struck = aim.struck_by(sh.results, persons, sh.t)
            f.struck = {g for g, _ in struck}
            met.append((r, sh, f, surface, thing, struck))
            fired.append(f)
            rows.append({"weapon": r["pawn"], **dict(zip(("fromX", "fromY", "fromZ"), sh.origin)), "other": r["player"]})
        of = {id(f): b for f, b in zip(fired, rows)}
        strikes = self._strikes([(f, sh, struck) for _, sh, f, _, _, struck in met], walked)
        for s in strikes:
            stays = persons[s.guid]
            # Whose body it was then: on their feet, or lying there wounded.
            who = next((p for p in reversed(stays) if p.time[0] <= s.t), stays[0])
            name = next(n for (n, _), rs in walked[s.guid].items() if rs[0]["time"] == who.time[0])
            side = next((t for t in self.teams.values() if who.team is not None and t.number == who.team), None)
            out.append(self._hit_row(s, name, side, of[id(s.shot)] if s.shot is not None else {}))
        blasts = {(s.report.t, s.report.middle): s.report for s in strikes if s.report is not None and s.report.middle is not None}
        for b in blasts.values():
            row = _row(Sample(b.t, *b.middle, 0.0, 0.0), "", None, None, "explosion", b.dealt, "", detail=b.dealt)  # type: ignore[misc]
            out.append({**row, "reason": cause_of(b.dealt), "blastInner": b.inner, "blastOuter": b.outer})
        for r, sh, f, surface, thing, struck in met:
            if f.end is not None:
                actor = self.actors.get(landed[sh.number]["guid"]) if sh.number in landed else None
                on = bool(f.struck) or thing.startswith("BP_") or actor is not None
                end = _row(Sample(sh.t, *f.end, r["yaw"], 0.0), r["player"], None, None, "impact", r["pawn"], "",
                           pitch=r["pitch"], entity=r["entity"], detail=" ".join(x for x in (surface, thing) if x))
                end.update(team=r["team"], faction=r["faction"], squad=r["squad"], reason="hit" if on else "ground",
                           weapon=r["pawn"])
                out.append(end)
        found, self.aim_check = aim.near_misses(fired, persons)
        hits = [r for r in out if r["event"] == "hit"]
        self.aim_check["struck"] = len(hits)
        self.aim_check["struckBy"] = sum(1 for r in hits if r.get("other"))
        self.aim_check["struckWhere"] = sum(1 for r in hits if r.get("hitBone"))
        reported = [s for s in strikes if s.report is not None]
        self.aim_check["reported"] = len(reported)
        self.aim_check["reportedShots"] = sum(1 for s in reported if s.at is not None and s.report.dealt and cause_of(s.report.dealt) == "bullet")
        self.aim_check["reportedShotsKnown"] = sum(1 for s in reported if s.shot is not None)
        fallen = {(r["entity"], r["time"]): r for r in dead if r["event"] in ("wounded", "death")}
        by = aim.killers(fired, fallen)
        for key, f in by.items():
            fallen[key].update(of[id(f)])
        self.aim_check["killersKnown"] = sum(1 for key in by if fallen[key]["event"] == "death")
        named = {(g, rs[0]["time"]): (n, rs[0]) for g, stays in walked.items() for (n, _), rs in stays.items()}
        for f, x in found:
            p = next(p for p in persons[x.key] if p.index(f.t) is not None)
            name, first = named[p.guid, p.time[0]]
            place = aim.back(x.pose[:3])
            row = _row(Sample(x.time, *place, x.pose.head, 0.0), name, None, None, "nearmiss", first["pawn"], "",
                       entity=x.key, stance=p.stance[p.index(f.t)] or "")
            row.update(team=first["team"], faction=first["faction"], squad=first["squad"], **of[id(f)],
                       **aim.hp.columns(x, f.end is None or f.calc or x.miss.kind == "cover",
                                        aim.up(f.end) if f.end is not None else None, aim.back))
            if f.end is None:
                row["missLevel"] = 0  # what stood in its way is not known
            out.append(row)
        return out

    def influence_rows(self, walkers: list[dict[str, Any]], dead: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        What helped or hindered a soldier while they shot (`influence.py`), a row a span, for the side file.
        What a file does not hold is named in `selfCheck.influences`.
        """
        gone = {r["entity"]: r["time"] for r in reversed(sorted((r for r in dead if r["event"] == "death"), key=lambda r: r["time"]))}
        carried: dict[int, list[int]] = {}
        for weapon, props in self.props.items():
            if influence.WEAPON_BIPOD in props and (who := self.carrier(weapon)):
                carried.setdefault(who, []).append(weapon)
        stays: dict[int, list[dict[str, Any]]] = {}
        for r in walkers:
            stays.setdefault(r["entity"], []).append(r)
        out: list[dict[str, Any]] = []
        for guid, rs in stays.items():
            rs.sort(key=lambda r: r["time"])
            times = [r["time"] for r in rs]
            closed = self.actors[guid].closed if guid in self.actors else None
            until = min(x for x in (closed, gone.get(guid), math.inf) if x is not None)
            props = self.props.get(guid, {})
            turns = sorted({times[0]} | {t for p in STANCE_PROPS for t, _ in props.get(p, ()) if t > times[0]})
            for columns in influence.of_soldier(is_bot(self.kind(guid)), props,
                                                [self.props[w][influence.WEAPON_BIPOD] for w in carried.get(guid, [])],
                                                [(t, self.posture(guid, t)["stance"]) for t in turns], until):
                at = rs[max(0, bisect.bisect_right(times, columns["inflFrom"]) - 1)]
                out.append({**at, "event": influence.EVENT, "time": columns["inflFrom"], **columns})
        self.influence_check = influence.check(out, any(not is_bot(self.kind(g)) for g in stays))
        return sorted(out, key=lambda r: (r["time"], r["player"]))

    def _strikes(self, met: list[tuple[aim.Fired, Shot, list[tuple[int, aim.Point]]]], walked: Iterable[int]) -> list[hurt.Strike]:
        """
        Every hit on a person (`hurt.py`): those a player's shot is recorded as making, those the game reported on a
        player's soldier - with the shot each was, which learns here where it ended - and a bot's other lost health.
        """
        out: list[hurt.Strike] = []
        per: dict[int, list[hurt.Strike]] = {}
        for f, sh, struck in met:
            for g, place in struck:
                bone = next((h["bones"][g] for h in sh.results if tuple(h["at"]) == place and g in h.get("bones", ())), "")
                per.setdefault(g, []).append(hurt.Strike(g, f.t, place, hurt.unit(f.way) if f.way else None, bone, f))
        shots = sorted((f for f, _, _ in met), key=lambda f: f.t)
        times = [f.t for f in shots]
        for g in walked:
            props = self.props.get(g, {})
            strikes = per.get(g, [])
            health = props.get("Health", [])
            if is_bot(self.kind(g)):
                for t, before, after in hurt.lost(strikes, hurt.falls(health, self.actors[g].opened)):
                    strikes.append(hurt.Strike(g, t, before=before, after=after, damage=before - max(after, 0.0)))
                out += strikes
                continue
            for r in hurt.reports(g, props, lambda p, t, g=g: self.value_at(g, p, t), self._guid_name):
                f = hurt.whose(r, shots[bisect.bisect_left(times, r.t - 5.0) : bisect.bisect_right(times, r.t + 1.0)])
                s = next((s for s in strikes if f is not None and s.shot is f and s.report is None), None)
                if s is None:
                    s = hurt.Strike(g, r.t, shot=f)
                    strikes.append(s)
                s.t, s.report, s.damage = r.t, r, r.damage
                s.at, s.way, s.bone = r.at or s.at, r.way or s.way, r.bone or s.bone
                left = [(t, v) for t, v in health if isinstance(v, (int, float)) and not isinstance(v, bool)]
                i = bisect.bisect_right([t for t, _ in left], r.t) - 1
                if i >= 0 and left[i][0] == r.t:
                    s.after, s.before = float(left[i][1]), float(left[i - 1][1]) if i else 100.0
                if f is not None:
                    f.struck.add(g)
                    f.reported.append((g, r.t))
                    if f.end is None:
                        f.end = r.at
            out += strikes
        return sorted(out, key=lambda s: s.t)

    def _hit_row(self, s: hurt.Strike, name: str, side: Team | None, by: dict[str, Any]) -> dict[str, Any]:
        """A hit's row: the person struck, where they were struck or else stood, and all that is known of it."""
        at = self._stood(s.guid, s.t)
        place = s.at or (at[:3] if at else (0.0, 0.0, 0.0))
        r = s.report
        row = _row(Sample(s.t, *place, at[3] if at else 0.0, 0.0), name, side, None, "hit", self.kind(s.guid), "",
                   health=s.after, entity=s.guid, detail=by.get("weapon") or (r.dealt if r else ""))
        row.update(by)
        why = cause_of(r.dealt) if r else "bullet" if s.shot is not None and not s.shot.blast else ""
        row["reason"], row["damageKind"] = why, hurt.KINDS.get(why, "")
        if r is not None and r.own and "other" not in row:
            row["other"] = name
        row.update(damage=s.damage, healthBefore=s.before, hitBone=s.bone)
        way = s.way
        if way is None and r is not None and r.middle is not None and at:
            way = hurt.unit([a - b for a, b in zip(at[:3], r.middle)])
        stance = self.posture(s.guid, s.t - 0.05)["stance"]
        boxes = aim.BOT if is_bot(self.kind(s.guid)) else aim.PLAYER
        fell = why == "fall"  # the place a fall is reported at is the ground's
        row.update(hurt.in_body(None if fell else s.at, None if fell else way, at, boxes.get(stance, boxes["stand"]).bottom))
        if s.shot is not None:
            row["Distance"] = math.dist(place, s.shot.start) / 100
        return row

    def _stood(self, guid: int, t: float) -> tuple[float, float, float, float] | None:
        """Where somebody was at `t`, between their samples: x, y, z (cm) and yaw."""
        track = self.tracks.get(guid)
        if not track:
            return None
        i = max(0, bisect.bisect_right(track, t, key=lambda s: s.t) - 1)
        a = track[i]
        if i + 1 < len(track) and 0 < track[i + 1].t - a.t < aim.STEP and t > a.t:
            b = track[i + 1]
            k = (t - a.t) / (b.t - a.t)
            return a.x + (b.x - a.x) * k, a.y + (b.y - a.y) * k, a.z + (b.z - a.z) * k, a.yaw
        return a.x, a.y, a.z, a.yaw

    def _occupant(self, guid: int, t: float) -> Player | None:
        """The player whose seat, at `t`, is on the actor `guid` or on what it is mounted on (a turret, a vehicle)."""
        chain: list[int] = []
        while guid and guid not in chain:
            chain.append(guid)
            guid = self.owner.get(guid) or 0
        for p in self.players.values():
            seat = self.value_at(p.guid, "CurrentSeat", t)
            seat = seat.get("guid") if isinstance(seat, dict) else None
            if not seat:
                continue
            holder = self.stream.subobjects.get(seat, seat) if self.stream else seat
            if holder in chain or self.owner.get(holder) in chain:
                return p
        return None

    def _pitch(self, guid: int, t: float) -> float | None:
        """
        A soldier's view pitch at `t`, degrees up. `RemoteViewPitch` is a byte
        spanning straight down (0) to straight up (255): on the demos read, its
        values lie around 120 at rest and reach 34 and 255 - the engine's own
        packing (a byte of a whole turn) would put soldiers 128 degrees under
        the horizon.
        """
        v = self.value_at(guid, "RemoteViewPitch", t)
        if not isinstance(v, int):
            return None
        return v * 180.0 / 255.0 - 90.0

    def posture(self, guid: int, t: float) -> dict[str, Any]:
        """
        How a soldier holds themselves at `t`, in the columns every 3DHeat converter writes it in: `stance` (`stand`,
        `crouch`, `prone`, and `down` for a wounded one, who lies where they fell), `airborne` (1 falling or
        jumping) and `aiming` (1 through the sights).

        A player's soldier sends the engine's own `bIsCrouched` and Squad's `bIsProne`, each only when it changes from
        its default (off); a bot sends `Stance` (0 stand, 1 crouch, 2 prone: checked on demos by the speeds each is
        moved at). `ReplicatedMovementMode` 3 is the engine's falling. Whether a bot aims is not sent.
        """
        mode = self.value_at(guid, "ReplicatedMovementMode", t)
        out: dict[str, Any] = {"airborne": float("nan") if not isinstance(mode, int) else float(mode == FALLING)}
        if self.value_at(guid, "bWounded", t) is True:
            return {**out, "stance": "down", "aiming": 0.0}
        if is_bot(self.kind(guid)):
            v = _small(self.value_at(guid, "Stance", t))
            return {**out, "stance": STANCES.get(v, "") if v is not None else "stand"}
        prone = self.value_at(guid, "bIsProne", t) is True
        crouched = self.value_at(guid, "bIsCrouched", t) is True
        aims = self.value_at(guid, "CharMoveComp.bAimDownSights", t) is True
        return {**out, "stance": "prone" if prone else "crouch" if crouched else "stand", "aiming": float(aims)}

    def casualties(self) -> list[dict[str, Any]]:
        """
        Every soldier and bot wounded, revived and killed, where it was then,
        from its `Health` and `bWounded`: wounded when `bWounded` turns on;
        revived when it turns off with health above 0; dead when the health
        falls below DEAD_BELOW (a player who gives up or bleeds out is set to
        -300), or - a bot, which is never wounded - to 0 or below. A bot lying there dead when the recording begins died
        before it: no row.
        """
        out: list[dict[str, Any]] = []
        for guid, props in self.props.items():
            kind = self.kind(guid)
            if not is_soldier(kind):
                continue
            track = self.tracks.get(guid)
            if not track:
                continue
            times = [s.t for s in track]
            bot = is_bot(kind)
            who = self._soldier_owner_name(guid) or (f"bot {guid}" if bot else f"soldier {guid}")
            p = next((pl for pl in self.players.values() if pl.name == who), None)

            hurt = [x for x, _ in props.get("ActualDamage", [])]

            def add(t: float, event: str, health: Any) -> None:
                i = max(0, bisect.bisect_right(times, t) - 1)
                s = track[i]
                team = self.team_of(p, t) if p else self.bot_team(guid)
                squad = self.squad_of(p, t) if p else None
                out.append(_row(Sample(t, s.x, s.y, s.z, s.yaw, 0.0), who, team, squad, event, kind, kind,
                                pitch=self._pitch(guid, t), health=health, entity=guid))
                # A player's soldier carries the game's report of its last hit; who dealt it the server leaves out.
                if event != "revived" and any(abs(x - t) <= 0.05 for x in hurt):
                    dealt = self._guid_name(self.value_at(guid, "DamageTypeClass", t))
                    out[-1].update(detail=dealt, reason=cause_of(dealt))

            for t, wounded in props.get("bWounded", []):
                health = self.value_at(guid, "Health", t)
                if wounded is True:
                    add(t, "wounded", health)
                elif isinstance(health, (int, float)) and health > 0:
                    add(t, "revived", health)
            for i, (t, health) in enumerate(props.get("Health", [])):
                if isinstance(health, (int, float)) and (health < DEAD_BELOW or (bot and health <= 0)):
                    if not (bot and i == 0 and t <= BEGINS):
                        add(t, "death", health)
                    break
        return out

    def _wounds(self, guid: int, since: float) -> list[float]:
        """When a person's health fell by a wound: full health is not sent, so their first value may be one already."""
        out, before = [], 100.0
        for t, v in self.props.get(guid, {}).get("Health", []):
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if v < before - 0.5 and t > since + 0.5:
                    out.append(t)
                before = v
        return out

    def _guid_name(self, v: Any) -> str:
        """The class or asset a property names, "" for none."""
        path = self.stream.guid_paths.get(v.get("guid"), "") if isinstance(v, dict) and self.stream is not None else ""
        return path_leaf(path)

    def _spans(self, p: Player) -> list[tuple[float, int]]:
        """
        (from time, pawn) for a player: their `CurrentPawn` changes, merged with
        the moments a soldier names them as its player state (and stops) - the
        soldier's link often arrives a moment before the player state's.
        """
        marks: list[tuple[float, int, int]] = [(t, pawn, 0) for t, pawn in p.pawns]
        for soldier, links in self.soldier_player.items():
            was = 0
            for t, ps in links:
                if ps == p.guid:
                    marks.append((t, soldier, 0))
                elif was == p.guid:
                    marks.append((t, 0, soldier))  # the soldier let go of the player
                was = ps
        marks.sort(key=lambda m: m[0])
        spans: list[tuple[float, int]] = []
        for t, pawn, released in marks:
            if released and (not spans or spans[-1][1] != released):
                continue  # the player had already moved on to another pawn
            spans.append((t, pawn))
        return spans

    def _soldier_owner_name(self, soldier: int) -> str:
        for _t, ps in self.soldier_player.get(soldier, []):
            if ps and ps in self.players and self.players[ps].name:
                return self.players[ps].name
        return ""


def _at(changes: list[tuple[float, int]], t: float) -> int:
    """The value in effect at `t` - the first one when `t` is before every change."""
    value = changes[0][1] if changes else 0
    for when, v in changes:
        if when > t:
            break
        value = v
    return value


def _small(v: Any) -> int | None:
    """A number of a few bits, which `decode` leaves as its bits."""
    if isinstance(v, dict) and isinstance(v.get("bits"), int) and v["bits"] <= 8 and v.get("hex"):
        return int(v["hex"], 16)
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _row(s: Sample, who: str, team: Team | None, squad: SquadUnit | None, event: str, what: str, seat: str,
         pitch: float | None = None, health: Any = None, entity: int | None = None, detail: str = "",
         stance: str = "", airborne: float = float("nan"), aiming: float = float("nan")):
    return {
        "entity": -1 if entity is None else entity, "detail": detail,
        "stance": stance, "airborne": airborne, "aiming": aiming,
        "time": s.t, "x": s.x, "y": s.y, "z": s.z, "yaw": s.yaw, "speed": s.speed,
        "player": who, "team": team.number if team and team.number is not None else -1,
        "faction": team.faction if team else "", "squad": squad.number if squad and squad.number is not None else -1,
        "event": event, "pawn": what, "seat": seat if seat != what else "",
        "pitch": float("nan") if pitch is None else pitch,
        "health": float(health) if isinstance(health, (int, float)) and not isinstance(health, bool) else float("nan"),
    }


def class_name(path: str) -> str:
    """`/Game/Blueprints/Soldiers/ABC/BP_Soldier_ABC_Rifleman.Default__BP_Soldier_ABC_Rifleman_C` -> `BP_Soldier_ABC_Rifleman`."""
    leaf = path.rsplit(".", 1)[-1]
    if leaf.startswith("Default__"):
        leaf = leaf[len("Default__"):]
    return leaf[:-2] if leaf.endswith("_C") else leaf


def is_soldier(kind: str) -> bool:
    """A soldier: a player's (`BP_Soldier...`) or a bot (`SQSquidBot`, the AI the seeding layers fill a server with)."""
    return kind.startswith("BP_Soldier") or is_bot(kind)


def is_bot(kind: str) -> bool:
    return kind.startswith("SQSquidBot")


#: What a row's `type` can be (`type_of`).
TYPES = ("Soldier", "Helicopter", "Boat", "Mortar", "Static weapon", "Vehicle", "Deployable", "Item", "Placeable")

#: The types whose class is the row's `vehicle`: the thing itself, not a person or a hand-held item.
NAMED_TYPES = ("Helicopter", "Boat", "Mortar", "Static weapon", "Vehicle", "Deployable", "Placeable")

#: What a weapon can be carried by, for a shot's `vehicle` and `type`.
CARRIERS = ("Soldier", "Helicopter", "Boat", "Mortar", "Static weapon", "Vehicle")

#: Words of a helicopter class's name, for one this demo never saw fly (its type is by the movement component
#: first: `Match.type_of`).
HELI_WORDS = {"loach", "uh60", "uh60m", "mh60", "mh60m", "ch146", "mi8", "mi17", "mi8amtsh", "z8", "z8g", "z9",
              "merlin", "wildcat", "mrh90", "taipan", "raven", "sa330", "puma", "uh1y", "ch178", "mh6", "ah6"}


def _folders(path: str) -> list[str]:
    """`/Game/Vehicles/X/BP_Y.BP_Y_C` -> ["Game", "Vehicles", "X"]: the package's folders, its own name dropped."""
    pkg = path.split(".", 1)[0]
    return [p for p in pkg.split("/") if p][:-1]


def type_of(path: str, name: str, heli: bool = False) -> str:
    """
    What an actor is, by the folder its class lives in (Squad's content tree) and its name:

    - `Soldier`: `/Game/Blueprints/Soldiers/`, a bot (`/Game/Blueprints/AI/SquidBots/`), or a soldier's name;
    - `Mortar` / `Static weapon`: an emplacement (`/Game/Vehicles/Emplaced_*`,
      `/Game/Gameplay/Deployables/Emplacements/`), a mortar by its name;
    - `Helicopter` (`heli`: it moved through the helicopter movement component, or its name says one), `Boat` (a
      RHIB or boat by its name), else `Vehicle`: a vehicle's own class, straight in its folder under `/Game/Vehicles/`
      (its turrets and weapons, one folder deeper, are none);
    - `Deployable` (the rest of `/Game/Gameplay/Deployables/`), `Item` (`/Game/Blueprints/Items/`), `Placeable`
      (`/Game/Blueprints/Placeable/`);
    - "" for anything else.
    """
    f = [x.lower() for x in _folders(path)]
    low = name.lower()
    words = {re.sub(r"\d+$", "", w) for w in re.split(r"[_\-\s]+", low) if w} | set(re.split(r"[_\s]+", low))
    if f[:3] == ["game", "blueprints", "soldiers"] or f[:4] == ["game", "blueprints", "ai", "squidbots"] or is_soldier(name):
        return "Soldier"
    emplaced = (f[:2] == ["game", "vehicles"] and len(f) >= 3 and f[2].startswith("emplaced")) or \
        f[:4] == ["game", "gameplay", "deployables", "emplacements"]
    if emplaced:
        return "Mortar" if "mortar" in low else "Static weapon"
    if f[:2] == ["game", "vehicles"] and len(f) == 3:
        if heli or words & HELI_WORDS:
            return "Helicopter"
        if "rhib" in low or "boat" in low:
            return "Boat"
        return "Vehicle"
    if f[:3] == ["game", "gameplay", "deployables"]:
        return "Deployable"
    if f[:3] == ["game", "blueprints", "items"]:
        return "Item"
    if f[:3] == ["game", "blueprints", "placeable"]:
        return "Placeable"
    return ""


#: A soldier's role by a word of its class's name (`role_of`), in this order: a squad leader pilot leads.
ROLE_WORDS = (
    ("leader", {"sl", "squadleader", "leader"}),
    ("medic", {"medic"}),
    ("mg", {"automaticrifleman", "machinegunner", "mg", "lmg", "hmg", "ar"}),
    ("at", {"lat", "hat", "at", "antitank"}),
    ("gl", {"grenadier", "gl"}),
    ("sniper", {"sniper"}),
    ("marksman", {"marksman"}),
    ("engineer", {"combatengineer", "engineer", "sapper"}),
    ("pilot", {"pilot"}),
    ("crewman", {"crewman", "crew"}),
    ("raider", {"raider"}),
    ("rifleman", {"rifleman", "recruit"}),
)


def role_of(name: str) -> str:
    """
    A soldier class's role (`BP_Soldier_<FACTION>_<Role...>`): `leader`, `medic`, `mg`, `at`, `gl`, `sniper`,
    `marksman`, `engineer`, `pilot`, `crewman`, `raider`, `rifleman`; "" for a bot or a name none of these words is in.
    """
    if not name.startswith("BP_Soldier_"):
        return ""
    parts = [re.sub(r"\d+$", "", w.lower()) for w in name[len("BP_Soldier_"):].split("_") if w]
    words = set(parts[1:]) if len(parts) > 1 else set(parts)
    for role, keys in ROLE_WORDS:
        if words & keys:
            return role
    return ""


def role_of_setting(path: str) -> str:
    """
    A role by its role settings asset (`/Game/Settings/Roles/ABC/ABC_AR_01.ABC_AR_01`, what a bot names): the
    words after the faction, as `role_of` reads a soldier class's; "" when none of them is a role's.
    """
    leaf = path.rsplit("/", 1)[-1].split(".", 1)[0]
    parts = [re.sub(r"\d+$", "", w.lower()) for w in leaf.split("_") if w]
    words = set(parts[1:]) if len(parts) > 1 else set(parts)
    for role, keys in ROLE_WORDS:
        if words & keys:
            return role
    return ""


def _leaf(g: Group) -> str:
    return g.path.rsplit(".", 1)[-1].rsplit("/", 1)[-1]


def load(path: str | Path) -> Match:
    buf = Path(path).read_bytes()
    return parse(buf, Path(path).stem)


def parse(buf: bytes, name: str = "replay", keep: bool = True) -> Match:
    replay = read(buf)
    eng = replay.header.engine_network_version if replay.header else 0
    keeper = Keeper() if keep else None
    if keeper:
        keep_container(keeper, replay, buf)
    players: dict[int, Player] = {}
    teams: dict[int, Team] = {}
    squads: dict[int, SquadUnit] = {}
    tracks: dict[int, list[Sample]] = {}
    owner: dict[int, int] = {}
    soldier_player: dict[int, list[tuple[float, int]]] = {}
    props: dict[int, dict[str, list[tuple[float, Any]]]] = {}
    census: dict[str, dict[str, int]] = {}
    shots: list[Shot] = []
    landings: list[tuple[float, int, dict]] = []
    helis: set[int] = set()
    errors = [0]

    def keep_prop(t: float, actor: Actor, g: Group, obj: int, prop: str, b: BitReader) -> Any:
        """Any property, decoded as far as it goes, kept where it changed - the actor's own, or a subobject's."""
        leaf = g.leaf
        counts = census.setdefault(leaf, {})
        counts[prop] = counts.get(prop, 0) + 1
        w = BitReader(b.value, b.end, b.pos)
        try:
            value = decode(prop, w)
        except ReadError:
            return None
        if prop in NOISE:
            return value
        # A subobject's under its own name where it has one (`wheel_L1.Health`), else its class's.
        key = prop if obj == actor.guid else f"{path_leaf(s.guid_paths[obj]) if obj in s.guid_paths else leaf}.{prop}"
        changes = props.setdefault(actor.guid, {}).setdefault(key, [])
        if not changes or changes[-1][1] != value:
            changes.append((t, value))
        return value

    def on_property(t: float, actor: Actor | None, g: Group, obj: int, prop: str, b: BitReader) -> Any:
        if actor is None:
            return None
        if prop == "ReplicatedMovement":
            census.setdefault(g.leaf, {})[prop] = census.setdefault(g.leaf, {}).get(prop, 0) + 1
            heli = g.leaf == "SQHelicopterMovementComponent"
            try:
                if heli:
                    m, clock = helicopter_movement(BitReader(b.value, b.end, b.pos))
                else:
                    m = rep_movement(BitReader(b.value, b.end, b.pos), eng)
            except ReadError:
                errors[0] += 1
                return None
            # A component's movement is not the actor's - but for a helicopter's movement component, which moves it.
            if obj == actor.guid or heli:
                if heli:
                    helis.add(actor.guid)
                v = m.velocity
                tracks.setdefault(actor.guid, []).append(
                    Sample(t, m.location.x, m.location.y, m.location.z, m.yaw,
                           (v.x * v.x + v.y * v.y + v.z * v.z) ** 0.5))
            return {**m.as_dict(), "clock": clock} if heli else m.as_dict()
        value = keep_prop(t, actor, g, obj, prop, b)
        if prop in IDS:
            value = None  # an online id: in the sidecar's bits only
        if prop not in WANTED:
            return value
        leaf = g.leaf
        try:
            if leaf == "SQPlayerState":
                p = players.setdefault(actor.guid, Player(actor.guid))
                if prop == "PlayerNamePrivate":
                    p.name = b.fstring().strip()
                elif prop == "TeamState":
                    p.teams.append((t, b.packed()))
                elif prop == "SquadState":
                    p.squads.append((t, b.packed()))
                elif prop == "CurrentPawn":
                    p.pawns.append((t, b.packed()))
            elif leaf == "SQTeamState":
                team = teams.setdefault(actor.guid, Team())
                if prop in NUMBER_NAMES and team.number is None:
                    team.number = b.i32()
                elif prop == "FactionSetupId":
                    team.faction = b.fname()
            elif leaf == "SQSquadState":
                sq = squads.setdefault(actor.guid, SquadUnit())
                if prop == "TeamId":
                    sq.team = b.i32()
                elif prop in NUMBER_NAMES:
                    sq.number = b.i32()
            elif prop == "PlayerState" and obj == actor.guid:
                soldier_player.setdefault(actor.guid, []).append((t, b.packed()))
            elif prop in ("Owner", "AttachParent") and obj == actor.guid:
                parent = b.packed()
                if parent and parent != actor.guid:
                    owner[actor.guid] = parent
        except ReadError:
            errors[0] += 1
        return value

    def on_rpc(t: float, actor: Actor, g: Group, obj: int, function: str, params: dict) -> None:
        shot = shot_of(t, actor.guid, function, params)
        if shot is not None:
            shots.append(shot)
        elif function == "MulticastOnImpact" and isinstance(params.get("Hit"), dict) and "guid" in params["Hit"] \
                and isinstance(params.get("ProjectileId"), int):
            landings.append((t, params["ProjectileId"], params["Hit"]))

    s = Stream(replay, buf, wanted=None, on_property=on_property, on_rpc=on_rpc, keep=keeper,
               decode_value=lambda n, b: decode_param(n, b, s))
    stats = s.run()
    for track in tracks.values():  # read in stream order, except the blocks of objects named after the stream
        track.sort(key=lambda x: x.t)
    for per in props.values():
        for changes in per.values():
            changes.sort(key=lambda x: x[0])
    # A seat pawn's owner may itself be attached to the vehicle: follow the chain to something that moves.
    for pawn in list(owner):
        seen = {pawn}
        target = owner[pawn]
        while target not in tracks and target in owner and target not in seen:
            seen.add(target)
            target = owner[target]
        owner[pawn] = target
    return Match(name, replay, stats, players, teams, squads, s.actors, tracks, owner, soldier_player, errors[0],
                 props, census, keeper, s, shots, landings, helis=helis)
