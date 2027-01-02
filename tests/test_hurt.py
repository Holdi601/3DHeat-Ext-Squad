"""What a hit did to a soldier: the game's report, whose shot it was, a bot's lost health (all made up)."""

from __future__ import annotations

import math

import pytest

from heat3d_ext_squad import aim, hurt, output
from heat3d_ext_squad.squad import Match, Shot
from test_aim import PLACES, array, bots_match, match, rows, vec
from writer import BitWriter


def kept(w: BitWriter) -> dict:
    """A property as `decode` keeps what it cannot read: its bits."""
    return {"bits": w.n, "hex": w.value.to_bytes((w.n + 7) // 8, "little").hex()}


def info(at, start, end, bone: str = "Bip01_Spine2", flags: int = 0x61, index: bool = True) -> dict:
    """An engine hit result as `HitInfo` holds it: place, normal, the piece of the way, objects, bone, index."""
    w = vec(BitWriter().bits(flags, 8).bits(0, 32), at).bits(0, 48)
    if not flags & 4:
        vec(w, at)
    if not flags & 8:
        w.bits(0, 48)
    vec(vec(w, start), end).bits(6, 32).packed(0).packed(0).packed(0xFFFFFFF).packed(0).bit(False).fstring(bone).i32(0)
    return kept(w.bits(0, 8) if index else w)


def middle(at) -> dict:
    w = BitWriter()
    for v in at:
        w.f64(v)
    return kept(w)


class Paths:
    guid_paths = {40: "/Game/X/BP_SmallArms_DamageType.BP_SmallArms_DamageType_C", 41: "/Script/Squad.SQWoundedDamageType",
                  42: "/Game/X/BP_Fragmentation_DamageType.BP_Fragmentation_DamageType_C"}
    guid_outers: dict = {}
    actors: dict = {}
    subobjects: dict = {}

    def group_for(self, path):
        return None


def struck(t=5.1, damage=40.0, after=60.0, at=(2970.0, 100.0, 20.0), way=(1.0, 0.0, 0.0), dealt=40, **more) -> dict:
    """ben (11, at 30 m, 1 m to the right) struck by a bullet along x."""
    start, end = [a - 300 * d for a, d in zip(at, way)], [a + 800 * d for a, d in zip(at, way)]
    return {"ServerTimestamp": [(t, 77.0)], "ActualDamage": [(t, damage)], "DamageTypeClass": [(t, {"guid": dealt})],
            "DamageEventClassID": [(t, 1)], "HitInfo": [(t, info(at, start, end))], "Health": [(t, after)], **more}


def bot_shoots(m: Match, *shots: Shot) -> Match:
    m.shots, m.stream = list(shots), Paths()
    return m


#: The bot's shot of `test_aim.bots_match` at ben's chest, and one beside it.
AT_HIM = Shot(5.0, 31, "MulticastFire", (50.0, 100.0, 20.0), (1.0, 0.0, 0.0))
BESIDE = Shot(5.02, 31, "MulticastFire", (50.0, 130.0, 20.0), (1.0, 0.0, 0.0))


def test_an_engine_hit_result_reads_with_its_bone():
    hit = hurt.hit_info(info((28923, -10856, -4378), (28892, -10737, -4367), (29171, -11819, -4462), "Bip01_R_Calf"))
    assert hit["at"] == (28923.0, -10856.0, -4378.0) and hit["bone"] == "Bip01_R_Calf"
    assert hit["way"] == pytest.approx((0.2488, -0.9648, -0.0847), abs=1e-3)
    # Without the index, and with the place written once.
    assert hurt.hit_info(info((1, 2, 3), (0, 2, 3), (9, 2, 3), flags=0xED, index=False)) == {"at": (1.0, 2.0, 3.0), "way": (1.0, 0.0, 0.0), "bone": "Bip01_Spine2"}
    assert hurt.hit_info(None) is None and hurt.hit_info({"bits": 5000}) is None and hurt.hit_info({"bits": 24, "hex": "ffffff"}) is None


def test_a_wound_by_a_bot_names_the_bot_the_weapon_and_the_place():
    m = bot_shoots(bots_match(None, {11: struck()}), BESIDE, AT_HIM)
    (hit,) = rows(m, "hit")
    assert (hit["player"], hit["other"], hit["weapon"], hit["detail"]) == ("ben", "bot 50", "BP_Gun", "BP_Gun")
    assert (hit["hitBone"], hit["damage"], hit["healthBefore"], hit["health"]) == ("Bip01_Spine2", 40.0, 100.0, 60.0)
    assert (hit["reason"], hit["damageKind"], hit["time"]) == ("bullet", "impact", 5.1)
    assert (hit["x"], hit["y"], hit["z"]) == (2970.0, 100.0, 20.0) and hit["fromX"] == 50.0 and hit["Distance"] == pytest.approx(29.2)
    # ben looks along x: struck in the back, 0.3 m behind his middle, 1.1 m over the ground.
    assert (hit["hitLocalX"], hit["hitLocalY"], hit["hitLocalZ"]) == pytest.approx((-0.3, 1.1, 0.0))
    assert (hit["hitDirX"], hit["hitDirY"], hit["hitDirZ"]) == pytest.approx((1.0, 0.0, 0.0))
    # The shot has its end now: on him, not a near miss.
    (end,) = rows(m, "impact")
    assert (end["player"], end["reason"], end["x"]) == ("bot 50", "hit", 2970.0)
    assert m.aim_check["reportedShots"] == m.aim_check["reportedShotsKnown"] == 1


def test_who_brought_him_down_is_known_by_the_report():
    down = struck(after=-0.03, bWounded=[(5.1, True)])
    m = bot_shoots(bots_match(None, {11: down}), BESIDE, AT_HIM)
    (w,) = rows(m, "wounded")
    assert (w["other"], w["weapon"], w["reason"]) == ("bot 50", "BP_Gun", "bullet")


def test_nobody_is_named_where_no_shot_or_two_peoples_lie_on_that_line():
    # Only the one beside (30 cm off), a shot of a second before, and one the other way: none was it.
    for shot in (BESIDE, Shot(3.9, 31, "MulticastFire", AT_HIM.origin, AT_HIM.direction), Shot(5.0, 31, "MulticastFire", (5000.0, 100.0, 20.0), (-1.0, 0.0, 0.0))):
        (hit,) = rows(bot_shoots(bots_match(None, {11: struck()}), shot), "hit")
        assert "other" not in hit and "Distance" not in hit and hit["detail"] == "BP_SmallArms_DamageType_C"
        assert hit["hitBone"] == "Bip01_Spine2" and hit["damage"] == 40.0
    r = hurt.Report(11, 5.1, 40.0, at=(2970.0, 100.0, 20.0), way=(1.0, 0.0, 0.0))
    a = aim.Fired(5.0, "a", 1, (50.0, 100.0, 20.0), (1.0, 0.0, 0.0))
    b = aim.Fired(5.05, "b", 1, (1050.0, 100.0, 20.0), (1.0, 0.0, 0.0))
    assert hurt.whose(r, [a]) is a and hurt.whose(r, [a, b]) is None


def test_a_far_shot_has_fallen_below_its_line():
    r = hurt.Report(11, 5.4, 40.0, at=(30000.0, 0.0, -137.5), way=hurt.unit((1.0, 0.0, -0.0109)))
    f = aim.Fired(5.0, "a", 1, (0.0, 0.0, 0.0), (1.0, 0.0, 0.0))
    assert hurt.whose(r, [f]) is f
    r.at = (30000.0, 0.0, 137.5)  # as far above it: not this one
    assert hurt.whose(r, [f]) is None


def test_a_blast_has_its_middle_its_reach_and_its_way():
    ben = struck(dealt=42)
    del ben["HitInfo"]
    ben |= {"DamageEventClassID": [(5.1, 2)], "Origin": [(5.1, middle((2500.0, 100.0, 0.0)))], "InnerRadius": [(5.1, 400.0)], "OuterRadius": [(5.1, 1800.0)],
            "PawnInstigator": [(5.1, {"guid": 11})]}
    m = bot_shoots(bots_match(None, {11: ben}), AT_HIM)
    (hit,) = rows(m, "hit")
    assert (hit["reason"], hit["damageKind"], hit["hitBone"], hit["other"]) == ("fragments", "explosion", "", "ben")  # his own grenade
    assert hit["hitDirX"] == pytest.approx(1.0) and "hitLocalX" not in hit
    (boom,) = rows(m, "explosion")
    assert (boom["x"], boom["blastInner"], boom["blastOuter"], boom["player"], boom["team"]) == (2500.0, 4.0, 18.0, "", -1)


def test_what_an_earlier_report_left_is_not_this_ones():
    # A bullet, then a blast a second later, whose event brings no hit result.
    ben = struck()
    ben["ServerTimestamp"].append((6.1, 78.0))
    ben["DamageEventClassID"].append((6.1, 2))
    ben["Origin"] = [(6.1, middle((2500.0, 100.0, 0.0)))]
    ben["Health"].append((6.1, 20.0))
    first, second = rows(bot_shoots(bots_match(None, {11: ben}), AT_HIM), "hit")
    # The same damage as before is not sent again, but the report is: two hits.
    assert (first["hitBone"], second["hitBone"]) == ("Bip01_Spine2", "") and (first["damage"], second["damage"]) == (40.0, 40.0)
    assert second["health"] == 20.0 and "other" not in second


def test_giving_up_is_no_hit():
    ben = {"ServerTimestamp": [(5.1, 7.0)], "ActualDamage": [(5.1, -300.0)], "DamageTypeClass": [(5.1, {"guid": 41})], "Health": [(5.1, -300.0)]}
    assert rows(bot_shoots(bots_match(None, {11: ben}), AT_HIM), "hit") == []


def test_a_bots_lost_health_goes_to_the_shot_recorded_as_striking_it():
    def at(t, bone):
        return Shot(t, 30, "MulticastFireMultipleProjectileEffects", (0.0, 0.0, 60.0), (1.0, 0.0, 0.0), results=[
            {"at": [1990.0, 0.0, 60.0], "stops": True, "persons": [12], "bones": {12: bone}, "surface": "PhysMat_Flesh", "object": ""}])

    m = match([at(5.0, "Bip01_Head"), at(5.1, "Bip01_Spine")], {10: PLACES[10], 12: PLACES[12]},
              {12: {"Health": [(0.0, 80.0), (5.05, 50.0), (5.15, -40.0), (7.0, -41.0)]}})
    m.actors[12].path = "Default__SQSquidBot_C"
    hits = rows(m, "hit")
    assert [(h["other"], h["hitBone"], h["healthBefore"], h["health"], h["damage"]) for h in hits] == [
        ("ann", "Bip01_Head", 80.0, 50.0, 30.0), ("ann", "Bip01_Spine", 50.0, -40.0, 50.0)]
    # Lost with no such shot near: a hit by nobody known, where the bot stood.
    m = match([], {12: PLACES[12]}, {12: {"Health": [(6.0, 55.0)]}})
    m.actors[12].path = "Default__SQSquidBot_C"
    (hit,) = rows(m, "hit")
    assert (hit["damage"], hit["health"], hit["x"], hit["hitBone"]) == (45.0, 55.0, 2000.0, "") and "other" not in hit and "hitLocalX" not in hit


def test_the_bone_behind_a_persons_mesh():
    names = {11: "CharacterMesh0", 7: "BP_Soldier_ABC_Rifleman1"}
    w = vec(BitWriter().bits(0xED, 8).bit(True), (10, 20, 30)).bits(0, 48)
    vec(vec(w, (0, 0, 0)), (10, 20, 30)).packed(9).packed(7).packed(11).bit(False).fstring("Bip01_Head").i32(0)
    (hit,) = aim.hit_results(array([w]), lambda g: names.get(g, ""), lambda g: g == 7)
    assert hit["persons"] == [7] and hit["bones"] == {7: "Bip01_Head"}


def test_the_place_in_the_body_turns_with_it():
    got = hurt.in_body((0.0, 100.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 90.0), -0.9)
    assert [got[k] for k in ("hitLocalX", "hitLocalY", "hitLocalZ")] == pytest.approx([1.0, 0.9, 0.0])
    assert [got[k] for k in ("hitDirX", "hitDirY", "hitDirZ")] == pytest.approx([1.0, 0.0, 0.0], abs=1e-9)
    assert hurt.in_body(None, None, None, 0.0) == {}


def test_the_table_has_the_columns():
    t = output.table(bot_shoots(bots_match(None, {11: struck()}), AT_HIM))
    assert set(hurt.COLUMNS) <= set(t.column_names)
    hit = next(r for r in t.to_pylist() if r["event"] == "hit")
    assert hit["hitBone"] == "Bip01_Spine2" and hit["health"] == 60.0 and math.isclose(hit["damage"], 40.0)
    assert next(r for r in t.to_pylist() if r["event"] == "position")["damage"] is None
