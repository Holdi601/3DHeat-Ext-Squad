"""Where the shots went: the calls that say it, the persons struck and narrowly missed - on made-up shots only."""

from __future__ import annotations

import math

import pytest

from heat3d_ext_squad import aim, output
from heat3d_ext_squad.bits import BitReader
from heat3d_ext_squad.squad import Match, Player, Sample, Shot, Team, decode, decode_param, shot_of
from heat3d_ext_squad.stream import Actor, Stats, Vec

from writer import BitWriter, packed

NAMES = {7: "PhysMat_Flesh", 9: "PhysMat_Wood", 11: "Shed_4", 13: "Mesh0", 50: "SQSquidBot", 15: "CharacterMesh0", 21: "Ground_0"}


def name(g: int) -> str:
    return NAMES.get(g, "")


def vec(w: BitWriter, xyz, n: int = 20) -> BitWriter:
    w.serialized_int(n | 1 << 6, 1 << 7)
    for c in xyz:
        w.bits(round(c), n)
    return w


def result(at, ids=(9, 11, 13)) -> BitWriter:
    w = BitWriter().bits(0xED, 8).bit(True)
    vec(w, at).bits(0, 48)
    vec(vec(w, (0, 0, 0)), at)
    for g in ids:
        w.packed(g)
    return w.bits(0, 9)


def through(at, ids=(9, 11, 13)) -> BitWriter:
    """An element of something the shot went through; a person's holds more bits before the GUIDs."""
    w = vec(BitWriter().bits(7, 3), [v * 10 for v in at]).bits(0, 28)
    if ids[0] == 7:
        w.bits(0, 170)
    w.append(BitWriter().bits(0xE8, 8).bit(True))
    vec(w, at).bits(0, 48)
    vec(vec(w, (0, 0, 0)), at)
    for g in ids:
        w.packed(g)
    return w.bits(0, 9)


def array(items: list[BitWriter]) -> BitReader:
    w = BitWriter().packed(len(items))
    for i, e in enumerate(items):
        w.packed(i + 1).packed(2).packed(e.n).append(e).packed(0)
    w.packed(0)
    return BitReader(w.value, w.n)


def bot_bytes(at, pitch, yaw) -> bytes:
    w = BitWriter().bit(True)
    for v in at:
        w.f64(v)
    for a in (pitch, yaw):
        w.bit(True).bits(round(a % 360 * 65536 / 360), 16)
    w.bit(False)
    return w.value.to_bytes(33, "little")


def test_what_a_shot_met_reads_in_order():
    got = aim.hit_results(array([through((1000, -200, 90)), through((1400, -200, 91), (7, 50, 15)), result((2000, -210, 80))]),
                          name, lambda g: g == 50)
    assert [h["at"] for h in got] == [[1000, -200, 90], [1400, -200, 91], [2000, -210, 80]]
    assert [h["stops"] for h in got] == [False, False, True]
    assert (got[0]["surface"], got[0]["object"]) == ("PhysMat_Wood", "Shed_4") and "persons" not in got[0]
    assert 50 in got[1]["persons"] and "persons" not in got[2]


def test_a_place_outside_any_map_is_not_read():
    far = BitWriter().bits(0xED, 8).bit(True).serialized_int(1 << 6, 1 << 7)  # three doubles
    for _ in range(3):
        far.f64(1e200)
    assert aim.hit_results(array([far]), name, lambda g: False) is None


def test_what_is_no_array_is_not_read():
    assert aim.hit_results(BitReader(0x1234567, 28), name, lambda g: False) is None
    assert aim.byte_array(BitReader(0, 8)) is None  # an empty one


def test_a_bots_shot_reads_from_its_bytes():
    raw = bot_bytes((1500.5, -2500.25, 180.0), -5.0, 135.0)
    w = [BitWriter().bits(b, 8) for b in raw]
    assert aim.byte_array(array(w)) == raw
    sh = shot_of(3.0, 40, "MulticastFire", {"Bytes": {"bytes": raw.hex()}})
    assert sh.origin == (1500.5, -2500.25, 180.0)
    assert math.degrees(math.atan2(sh.direction[1], sh.direction[0])) == pytest.approx(135.0, abs=0.01)
    assert math.degrees(math.asin(sh.direction[2])) == pytest.approx(-5.0, abs=0.01)
    # A grenade's throw: the same call, other bytes.
    assert shot_of(3.0, 40, "MulticastFire", {"Bytes": {"bytes": (raw[:32] + b"\x01").hex()}}) is None


def test_a_projectiles_number_stays_a_number():
    n = 0x20EF9A0400000005
    assert decode_param("UniqueProjectileId", BitReader(n, 64)) == n


def landing(at, ids=(9, 21, 13), flags=0x79) -> BitReader:
    w = BitWriter().bits(flags, 8).f32(0.5)
    vec(w, at).bits(0, 48)
    vec(vec(vec(w, at), (0, 0, 0)), at)
    for g in ids:
        w.packed(g)
    return BitReader(w.value, w.n)


def test_landings_on_the_ground_find_its_origin_from_the_launches():
    origin = (-5000.0, 3000.0, 100.0)
    shots = []
    for start, end in (((0, 0, 5000), (9000, 1000, 50)), ((2000, 500, 5000), (7000, -4000, 60)), ((-300, 900, 4000), (100, 9000, 20))):
        d = [b - a for a, b in zip(start, end)]
        hit = aim.impact(landing([e - o for e, o in zip(end, origin)]), name)
        assert (hit["object"], hit["guid"]) == ("Ground_0", 21)
        shots.append((21, hit["from"], start, d))
    assert aim.grounds(shots)[21] == pytest.approx(origin, abs=1.0)
    assert aim.grounds(shots[:2]) == {}
    # One that did not fly its line: nothing is said for any.
    assert aim.grounds([*shots, (21, [0, 0, 0], (0, 0, 0), (0, 0, 1))]) == {}


def soldier(guid: int, kind: str = "BP_Soldier_ABC_Rifleman1", opened: float = 0.0) -> Actor:
    return Actor(guid=guid, channel=guid, opened=opened, location=Vec(0, 0, 0), path=f"/Game/Blueprints/Soldiers/{kind}.Default__{kind}_C")


def match(shots, places: dict[int, tuple], props=None) -> Match:
    """ann (10, team 1) with a rifle (30); ben (11), cat (12) of team 2; dan (13) of team 1. All stand still."""
    actors = {g: soldier(g) for g in places}
    actors[30] = Actor(guid=30, channel=30, opened=0.0, location=Vec(0, 0, 0), path="/Game/Blueprints/Items/BP_Rifle.Default__BP_Rifle_C")
    who = {10: ("ann", 5), 11: ("ben", 6), 12: ("cat", 6), 13: ("dan", 5)}
    players = {g + 100: Player(g + 100, who[g][0], teams=[(0.0, who[g][1])], pawns=[(0.0, g)]) for g in places if g in who}
    m = Match("m", None, Stats(), players, {5: Team(1, "ABC"), 6: Team(2, "XYZ")}, {}, actors,
              {g: [Sample(t / 2, *at, 0.0, 0.0) for t in range(20)] for g, at in places.items()},
              {30: 10}, {g: [(0.0, g + 100)] for g in places if g in who}, 0,
              {g: {"PlayerState": [(0.0, {"guid": g + 100})], **(props or {}).get(g, {})} for g in places}, {})
    m.shots = shots
    return m


def shot(end, start=(0.0, 0.0, 60.0), persons=(), t=5.0) -> Shot:
    d = [b - a for a, b in zip(start, end)]
    n = math.sqrt(sum(v * v for v in d))
    met = [{"at": list(at), "stops": False, "persons": [g]} for g, at in persons]
    return Shot(t, 30, "MulticastFireMultipleProjectileEffects", start, tuple(v / n for v in d),
                results=[*met, {"at": list(end), "stops": True, "surface": "PhysMat_Wood", "object": "Shed_4"}])


PLACES = {10: (0.0, 0.0, 0.0), 11: (3000.0, 200.0, 0.0), 12: (2000.0, 0.0, 0.0), 13: (1500.0, 100.0, 0.0)}


def rows(m: Match, event: str) -> list[dict]:
    return [r for r in m.rows() if r["event"] == event]


def test_a_shot_strikes_one_and_narrowly_misses_another():
    m = match([shot((4000.0, 0.0, 60.0), persons=[(12, (1990.0, 0.0, 60.0))])], PLACES)
    (hit,) = rows(m, "hit")
    assert (hit["player"], hit["other"], hit["team"], hit["x"]) == ("cat", "ann", 2, 1990.0)
    (end,) = rows(m, "impact")
    assert (end["player"], end["x"], end["reason"], end["detail"]) == ("ann", 4000.0, "hit", "PhysMat_Wood Shed_4")
    # ben is 2 m to the right (y grows to the right of x): he looks along the shot, so it passed on his left.
    (miss,) = rows(m, "nearmiss")
    assert (miss["player"], miss["other"], miss["missKind"], miss["missRole"]) == ("ben", "ann", "beside", "bystander")
    assert miss["missDistance"] == pytest.approx(1.7, abs=0.01) and miss["missRight"] == pytest.approx(-2.0, abs=0.01)
    assert miss["missCalc"] == 0 and (miss["impactX"], miss["impactY"]) == pytest.approx((4000.0, 0.0), abs=0.1)
    assert (miss["closeX"], miss["closeY"]) == pytest.approx((3000.0, 0.0), abs=30)
    assert m.aim_check["nearMisses"] == 1 and m.aim_check["struck"] == 1 and m.aim_check["nearAccuracy"] == aim.NEAR_ACCURACY


def test_never_ones_own_side():
    m = match([shot((4000.0, 0.0, 60.0))], {10: PLACES[10], 13: PLACES[13]})
    assert rows(m, "nearmiss") == [] and rows(m, "impact")[0]["reason"] == "ground"


def test_a_shot_into_the_ground_before_someone_is_short():
    m = match([shot((2850.0, 0.0, -90.0))], {10: PLACES[10], 11: (3000.0, 0.0, 0.0)})
    (miss,) = rows(m, "nearmiss")
    assert miss["missKind"] == "short" and miss["missDistance"] == pytest.approx(1.25, abs=0.02)
    assert miss["missPassUp"] < 0
    # 5 m before them a bullet is no near miss, a rocket (a shot with a number) is.
    far = shot((2500.0, 0.0, -90.0))
    assert rows(match([far], {10: PLACES[10], 11: (3000.0, 0.0, 0.0)}), "nearmiss") == []
    far.number = 77
    (miss,) = rows(match([far], {10: PLACES[10], 11: (3000.0, 0.0, 0.0)}), "nearmiss")
    assert miss["missKind"] == "short" and miss["missDistance"] == pytest.approx(4.75, abs=0.02) and miss["missNear"] == pytest.approx(0.475, abs=0.01)


def test_a_bullet_further_than_two_metres_is_no_near_miss():
    m = match([shot((4000.0, 0.0, 60.0))], {10: PLACES[10], 11: (3000.0, 240.0, 0.0)})
    assert rows(m, "nearmiss") == []
    m = match([shot((4000.0, 0.0, 60.0))], {10: PLACES[10], 11: (3000.0, 80.0, 0.0)})
    (miss,) = rows(m, "nearmiss")
    # 0.5 m is "near"; a recorded end says itself that nothing stood in the way before it.
    assert miss["missNear"] == pytest.approx(1.0) and "missLevel" not in miss


def test_a_burst_is_one_situation():
    m = match([shot((4000.0, 0.0, 60.0), t=t) for t in (5.0, 5.1, 5.2, 8.0)], {10: PLACES[10], 11: (3000.0, 80.0, 0.0)})
    assert [r["burst"] for r in rows(m, "nearmiss")] == [1, 1, 1, 2]
    assert (m.aim_check["nearMisses"], m.aim_check["situations"], m.aim_check["walls"]) == (4, 2, False)


def test_a_killer_is_named_only_where_the_strike_is_recorded():
    dies = {12: {"Health": [(5.1, -300.0)]}}
    struck = shot((4000.0, 0.0, 60.0), persons=[(12, (1990.0, 0.0, 60.0))])
    (death,) = rows(match([struck], PLACES, dies), "death")
    assert (death["player"], death["other"], death["weapon"]) == ("cat", "ann", "BP_Rifle")
    # Nobody's shot, one that only passed, or a strike a second before: no name.
    for shots in ([], [shot((4000.0, 0.0, 60.0))], [shot((4000.0, 0.0, 60.0), persons=[(12, (1990.0, 0.0, 60.0))], t=4.0)]):
        (death,) = rows(match(shots, PLACES, dies), "death")
        assert "other" not in death
    # Another shot of unknown end ran through them just then: it may have been that one.
    a = aim.Fired(5.0, "ann", 1, (0, 0, 0), (1, 0, 0), struck={12})
    b = aim.Fired(4.9, "bot 9", 1, (0, 0, 0), (1, 0, 0), through=12)
    assert aim.killers([a], [(12, 5.1)]) == {(12, 5.1): a} and aim.killers([a, b], [(12, 5.1)]) == {}
    # Two who struck them at once: not said either.
    c = aim.Fired(5.05, "dan", 1, (0, 0, 0), (1, 0, 0), struck={12})
    assert aim.killers([a, c], [(12, 5.1)]) == {}


def test_what_wounded_a_player():
    class Paths:
        guid_paths = {40: "/Game/X/BP_SmallArms_DamageType.BP_SmallArms_DamageType_C", 41: "/Script/Squad.SQWoundedDamageType"}

    ben = {"bWounded": [(2.0, True)], "Health": [(0.0, 100.0), (2.0, 0.0), (4.0, -300.0)],
           "ActualDamage": [(2.0, 60.0), (4.0, -300.0)], "DamageTypeClass": [(2.0, {"guid": 40}), (4.0, {"guid": 41})]}
    m = match([], PLACES, {11: ben})
    m.stream = Paths()
    got = m.casualties()
    assert [(r["event"], r["reason"], r["detail"]) for r in got] == [
        ("wounded", "bullet", "BP_SmallArms_DamageType_C"), ("death", "bled out or gave up", "SQWoundedDamageType")]
    # No report of that moment: nothing is said, not the last one's cause.
    m.props[11]["ActualDamage"] = []
    assert all("reason" not in r for r in m.casualties())


def test_a_bot_killed_outright_is_dead_and_one_that_lay_there_is_not():
    # Health of exactly 0 is 32 zero bits, which read as an empty string as well: a third of a demo's bots die so.
    zero = lambda: BitReader(0, 32)
    assert decode("Health", zero()) == 0.0 and isinstance(decode("Health", zero()), float)
    assert decode("DamageEventClassID", zero()) == 0 and decode("DamageEventClassID", BitReader(2, 32)) == 2
    assert decode("SquadName", zero()) == ""
    m = bots_match()
    m.tracks[50] = [Sample(t, 0.0, 0.0, 0.0, 0.0, 0.0) for t in range(9)]
    m.props[50]["Health"] = [(5.0, 0.0)]
    assert [(r["event"], r["time"], r["health"]) for r in m.casualties()] == [("death", 5.0, 0.0)]
    m.props[50]["Health"] = [(0.02, 0.0)]
    assert m.casualties() == []


def test_a_person_named_by_chance_far_from_the_shot_is_not_struck():
    m = match([shot((4000.0, 0.0, 60.0), persons=[(11, (1000.0, 0.0, 60.0))])], PLACES)
    assert rows(m, "hit") == [] and len(rows(m, "nearmiss")) >= 1


def test_nobody_is_missed_after_their_death():
    m = match([shot((4000.0, 0.0, 60.0))], PLACES, {11: {"Health": [(1.0, 100.0), (4.0, -300.0)]}, 12: {"Health": [(4.0, -300.0)]}})
    assert rows(m, "nearmiss") == []


def test_who_was_revived_is_missed_and_struck_again():
    # ben went down at 2 s and was on his feet again at 4 s, with the same soldier.
    ben = {"bWounded": [(2.0, True), (4.0, False)], "Health": [(0.0, 100.0), (2.0, 0.0), (3.9, 25.0)]}
    down = match([shot((4000.0, 0.0, 60.0), t=3.0)], PLACES, {11: ben})
    assert rows(down, "nearmiss") == []
    m = match([shot((4000.0, 0.0, 60.0)), shot((4000.0, 0.0, 60.0), persons=[(11, (2990.0, 200.0, 60.0))], t=6.0)], PLACES, {11: ben})
    assert "ben" in [r["player"] for r in rows(m, "nearmiss")]
    assert [r["player"] for r in rows(m, "hit")] == ["ben"]


def test_a_shooter_who_died_later_keeps_their_shots():
    gone = {10: {"PlayerState": [(0.0, {"guid": 110}), (8.0, {"guid": 0})]}}
    m = match([shot((4000.0, 0.0, 60.0))], PLACES, gone)
    (fire,) = rows(m, "fire")
    assert (fire["player"], fire["team"]) == ("ann", 1) and rows(m, "nearmiss")


def bots_match(walk: tuple[float, float] | None = (0.0, 3000.0), props=None) -> Match:
    """bot 50 of team 1 at the origin with a rifle (31), ben and cat of team 2; dan walked along the x axis, from and to."""
    m = match([], {11: (3000.0, 100.0, 0.0), 12: (6000.0, 600.0, 0.0)}, props)
    bot = "SQSquidBot"
    m.actors[50] = soldier(50, bot)
    m.actors[31] = Actor(guid=31, channel=31, opened=0.0, location=Vec(0, 0, 0), path="/Game/Blueprints/Items/BP_Rifle.Default__BP_Rifle_C")
    m.actors[31].path = "Default__Weapon_C"
    m.props[31] = {"SQSoldierInventoryItem_C.EquipableItem": [(0.0, "/Game/Blueprints/Items/Rifles/BP_Gun.BP_Gun_C")]}
    m.owner[31] = 50
    m.tracks[50] = [Sample(0.0, 0.0, 0.0, 0.0, 0.0, 0.0)]
    m.props[50] = {"BP_SQFactionSetup_9_X": [(0.0, "/Game/Settings/FactionSetups/ABC/ABC.ABC")]}
    if walk:
        m.actors[13] = soldier(13)
        a, b = walk
        m.tracks[13] = [Sample(t / 5, a + (b - a) * t / 20, 0.0, 0.0, 0.0, 0.0) for t in range(21)]
    return m


ALONG = Shot(5.0, 31, "MulticastFire", (50.0, 0.0, 60.0), (1.0, 0.0, 0.0))


def test_a_bots_shot_is_the_bots_and_goes_to_whom_it_pointed_at():
    # cat stands behind ben and further off the line: nothing says the shot got there.
    m = bots_match()
    m.shots = [ALONG]
    (fire,) = rows(m, "fire")
    assert (fire["player"], fire["team"], fire["faction"], fire["pawn"]) == ("bot 50", 1, "ABC", "BP_Gun")
    (miss,) = rows(m, "nearmiss")
    assert (miss["player"], miss["other"], miss["missCalc"], miss["missKind"], miss["missRole"]) == ("ben", "bot 50", 1, "beside", "target")
    assert miss["missLevel"] == 0  # what stood in its way is not known
    assert rows(m, "impact") == [] and "impactX" not in miss
    # Through somebody: most likely a hit, which the demo does not tell, so no near miss; and at nobody, nothing is said.
    m.shots = [Shot(5.0, 31, "MulticastFire", (50.0, 100.0, 0.0), (1.0, 0.0, 0.0)),
               Shot(6.0, 31, "MulticastFire", (50.0, 0.0, 60.0), (0.0, 1.0, 0.0))]
    assert rows(m, "nearmiss") == [] and (m.aim_check["endUnknown"], m.aim_check["through"], m.aim_check["atNobody"]) == (2, 1, 1)


def test_a_bots_near_miss_is_told_only_where_its_way_was_open():
    # Nobody walked there, or only half of the way: something may have stopped it, so it is counted and not told.
    for walk in (None, (0.0, 1500.0)):
        m = bots_match(walk)
        m.shots = [ALONG]
        assert rows(m, "nearmiss") == [] and m.aim_check["wayUnknown"] == 1 and m.aim_check["nearMisses"] == 0
    # A floor further up says nothing about this one.
    m = bots_match()
    m.tracks[13] = [Sample(x.t, x.x, x.y, 400.0, 0.0, 0.0) for x in m.tracks[13]]
    m.shots = [ALONG]
    assert rows(m, "nearmiss") == [] and m.aim_check["wayUnknown"] == 1
    # The same bot wounded him half a second later: open then, and closed again three seconds on.
    m = bots_match(None, {11: {"Health": [(5.6, 40.0)]}})
    m.shots = [ALONG, Shot(5.5, 31, "MulticastFire", (50.0, 100.0, 0.0), (1.0, 0.0, 0.0)),
               Shot(8.5, 31, "MulticastFire", (50.0, 0.0, 60.0), (1.0, 0.0, 0.0))]
    (miss,) = rows(m, "nearmiss")
    assert (miss["time"], miss["player"], miss["other"]) == (5.0, "ben", "bot 50") and m.aim_check["wayUnknown"] == 1


def test_the_table_has_the_columns():
    m = match([shot((4000.0, 0.0, 60.0))], PLACES)
    t = output.table(m)
    assert set(aim.COLUMNS) <= set(t.column_names)
    r = next(r for r in t.to_pylist() if r["event"] == "nearmiss")
    assert r["weapon"] == "BP_Rifle" and r["missKind"] == "beside" and r["fromX"] == 0.0
    assert next(r for r in t.to_pylist() if r["event"] == "position")["missDistance"] is None
