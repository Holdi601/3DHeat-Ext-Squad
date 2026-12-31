"""What helped or hindered a soldier while they shot, on made-up soldiers."""

import json

import pyarrow.parquet as pq

from heat3d_ext_squad import output

from test_aim import PLACES, bots_match, match


def said(m):
    m.rows()
    return m.influences


def spans(m, id_, player=None):
    return [(r["player"], r["inflFrom"], r.get("inflTo")) for r in said(m) if r["inflId"] == id_ and player in (None, r["player"])]


def test_a_players_stance_bipod_sights_and_bleeding_are_spans():
    m = match([], PLACES, {10: {"bIsCrouched": [(1.2, True), (3.1, False)], "bIsProne": [(4.0, True), (6.0, False)],
                                "bIsBipodDeployed": [(4.5, True), (5.5, False)],
                                "CharMoveComp.bAimDownSights": [(0.0, False), (2.0, True), (2.5, False)],
                                "bIsBleeding": [(7.0, True)]}})
    # From the moment the state changed, not from the next sample of where they were.
    assert spans(m, "crouched") == [("ann", 1.2, 3.1)] and spans(m, "prone") == [("ann", 4.0, 6.0)]
    assert spans(m, "deployed") == [("ann", 4.5, 5.5)] and spans(m, "ads") == [("ann", 2.0, 2.5)]
    assert spans(m, "bleeding") == [("ann", 7.0, None)]
    by = {r["inflId"]: r for r in said(m)}
    # The makers say how these work; of the sights and a wound they do not.
    assert [by[i]["inflEffect"] for i in ("crouched", "prone", "deployed", "ads", "bleeding")] == [1, 1, 1, 0, 0]
    assert by["prone"]["inflSizeSource"] == "developer" and "inflFactor" not in by["prone"]
    assert (by["prone"]["team"], by["prone"]["x"], by["prone"]["time"]) == (1, 0.0, 4.0)


def test_a_state_ends_with_nothing_said_when_its_soldier_dies():
    m = match([], PLACES, {10: {"bIsCrouched": [(1.0, True), (8.0, False)], "bIsBleeding": [(7.0, True)], "Health": [(5.0, -300.0)]}})
    assert spans(m, "crouched") == [("ann", 1.0, None)] and spans(m, "bleeding") == []


def test_a_wounded_soldier_lies_and_is_not_prone():
    m = match([], PLACES, {10: {"bIsCrouched": [(1.0, True)], "bWounded": [(2.0, True), (4.0, False)], "Health": [(4.0, 20.0)]}})
    assert spans(m, "crouched") == [("ann", 1.0, 2.0), ("ann", 4.0, None)] and spans(m, "prone") == []


def test_a_bots_stamina_goes_in_steps_and_nothing_is_said_of_its_effect():
    m = bots_match()
    m.props[50].update({"Stance": [(1.0, 1)], "Stamina": [(0.0, 100.0), (1.0, 94.0), (2.0, 90.0), (3.0, 81.0), (4.0, 79.0), (5.0, 100.0)]})
    m.props[31]["Use Bipod"] = [(0.0, False), (2.0, True), (3.0, False)]
    got = [r for r in said(m) if r["player"] == "bot 50"]
    assert [(r["inflFrom"], r.get("inflTo"), r["inflLevel"]) for r in got if r["inflId"] == "stamina"] == [(2.0, 4.0, 0.9), (4.0, 5.0, 0.8)]
    assert spans(m, "crouched") == [("bot 50", 1.0, None)] and spans(m, "deployed") == [("bot 50", 2.0, 3.0)]
    assert {r["inflEffect"] for r in got} == {0} and all("inflSizeSource" not in r for r in got)


def test_what_no_demo_holds_is_said():
    m = match([], PLACES, {10: {"bIsProne": [(4.0, True)]}})
    m.rows()
    got = m.influence_check
    assert got["rows"] == {"prone": 1} and {"suppressed", "stamina"} <= set(got["notRecorded"])


def test_they_are_in_a_file_of_their_own_and_not_in_the_table(tmp_path, monkeypatch):
    # The made-up match has no demo behind it for the rest of the document.
    monkeypatch.setattr(output, "summary", lambda m, rows, side: {"selfCheck": {"influences": dict(m.influence_check)}})
    m = match([], PLACES, {10: {"bIsProne": [(4.0, True)]}})
    plain = match([], PLACES, {})
    assert len(m.rows()) == len(plain.rows()) and not [r for r in m.rows() if r["event"] == "influence"]
    t = output.table(m)
    assert not [c for c in t.column_names if c.startswith("infl")]
    data, doc = output.write(m, tmp_path)
    side = data.with_suffix(".influences.parquet")
    t = pq.read_table(side)
    assert t.schema.metadata[b"heat3d.influences.version"] == b"4" and side.name in m.sidecars
    (r,) = t.to_pylist()
    assert (r["inflId"], r["inflEffect"], r["inflFrom"], r["inflTo"]) == ("prone", 1, 4.0, None)
    assert (r["event"], r["player"], r["entity"], r["team"], r["time"], r["match"]) == ("influence", "ann", 10, 1, 4.0, m.name)
    got = json.loads(doc.read_text(encoding="utf-8"))["selfCheck"]["influences"]
    assert (got["sidecar"], got["count"], got["format"]) == (side.name, 1, "4")
    # A later conversion that finds none leaves no old file beside it.
    output.write(plain, tmp_path)
    assert not side.exists()
