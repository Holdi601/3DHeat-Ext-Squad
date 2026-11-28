"""The written table's `mapSide` / `mapSideFrom`: the spawn rule on soldiers' first rows (synthetic rows only)."""

from __future__ import annotations

from types import SimpleNamespace

from heat3d_ext_squad import output


def _row(t, player, team, x, y, event="position"):
    return {"time": t, "x": x, "y": y, "z": 0.0, "yaw": 0.0, "speed": 0.0, "player": player, "team": team,
            "faction": "", "squad": -1, "event": event, "pawn": "BP_Soldier_X", "seat": ""}


def test_south_team_is_side_one_and_placed_things_do_not_count():
    rows = [
        # A deployable of a team-2 player, placed far south before they spawn: not a spawn (no team either).
        _row(0.0, "b0", -1, 0.0, 90000.0, "spawn"),
        # Team 2 spawns north (smaller y: the viewer's north), team 1 south.
        *[_row(1.0 + i, f"a{i}", 1, 100.0 * i, 50000.0) for i in range(3)],
        *[_row(1.5 + i, f"b{i}", 2, 100.0 * i, -50000.0) for i in range(3)],
        # Later a team-1 shot far north, and a player who changed sides: their team number's side, not their own.
        _row(60.0, "a0", 1, 0.0, -60000.0, "fire"),
        _row(90.0, "a1", 2, 0.0, -50000.0),
    ]
    t = output.table(SimpleNamespace(name="m"), rows)
    assert "mapSide" in output.HINTS["columns"]["extra"] and "mapSideFrom" in output.HINTS["columns"]["extra"]
    assert str(t.schema.field("mapSide").type) == "int8"
    got = {(p, tm, s, f) for p, tm, s, f in zip(t.column("player").to_pylist(), t.column("team").to_pylist(),
                                                t.column("mapSide").to_pylist(), t.column("mapSideFrom").to_pylist())}
    assert ("b0", -1, 0, "unknown") in got
    assert {(p, s) for p, tm, s, f in got if tm == 1} == {("a0", 1), ("a1", 1), ("a2", 1)}
    assert {(p, s) for p, tm, s, f in got if tm == 2} == {("b0", 2), ("b1", 2), ("b2", 2), ("a1", 2)}
    assert {f for p, tm, s, f in got if tm > 0} == {"spawn"}
    check = output.side_check(t)
    assert check["oneTeamEachSide"] is True and check["teamOfSide"] == {"1": 1, "2": 2}
    assert check["rows"]["unknown"] == 1


def test_one_team_only_is_unknown():
    t = output.table(SimpleNamespace(name="m"), [_row(1.0 + i, f"a{i}", 1, 0.0, 100.0 * i) for i in range(3)])
    assert set(t.column("mapSide").to_pylist()) == {0}
    assert set(t.column("mapSideFrom").to_pylist()) == {"unknown"}
