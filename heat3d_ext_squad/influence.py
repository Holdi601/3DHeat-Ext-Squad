"""
What helped or hindered a soldier while they shot, as the rows of a match's side file (docs/influences.md): their stance, a
bipod, the sights, bleeding, and a bot's stamina - every state of that kind a demo holds. The rows' form is every 3DHeat
converter's (`heat3d_influence.py`).

Which way a state works is stated only where Squad's makers say so of a player's soldier: the sights line up faster crouched, and
fastest prone or with the bipod down (Offworld Industries, "Infantry Combat Overhaul"). By how much, no demo says. A bot of the
seeding layers is another program: nothing says what its stance, bipod or stamina do to its shots.
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

from . import heat3d_influence as infl

COLUMNS = infl.COLUMNS
EVENT = infl.EVENT
ROLE = infl.ROLE
FORMAT = infl.FORMAT.decode()
side_table = infl.side_table

#: A bot's weapon says this of its bipod; a player's soldier `bIsBipodDeployed`.
WEAPON_BIPOD = "Use Bipod"

STANCE = {"crouch": infl.Influence("crouched", "Crouched", "stance", infl.HELPS, "aimTime", size_source="developer"),
          "prone": infl.Influence("prone", "Prone", "stance", infl.HELPS, "aimTime", size_source="developer")}
BIPOD = infl.Influence("deployed", "Bipod deployed", "stance", infl.HELPS, "aimTime", size_source="developer")
SIGHTS = infl.Influence("ads", "Aiming through the sights", "stance")
BLEEDING = infl.Influence("bleeding", "Bleeding", "status")
STAMINA = infl.Influence("stamina", "Stamina", "load")
#: A bot's stamina runs from 0 to this.
FULL = 100.0

#: What Squad has and no demo says: suppression, a held breath and the weapon's recoil and sway are worked out on the player's PC.
NEVER = ("suppressed", "breath-held", "burst-recoil")

Changes = Sequence[tuple[float, Any]]


def of_soldier(bot: bool, props: dict[str, Changes], bipods: Iterable[Changes], stances: Changes, until: float) -> list[dict[str, Any]]:
    """The rows' own columns for one soldier, whose states count `until` they die or their actor is gone."""
    def known(i: infl.Influence) -> infl.Influence:
        return i._replace(effect=infl.UNSAID, what="", size_source="") if bot else i

    out = [infl.row(known(STANCE[s.value]), s) for s in infl.words(((t, v if v in STANCE else None) for t, v in stances), until)]
    for changes in (props.get("bIsBipodDeployed", ()), *bipods):
        out += [infl.row(known(BIPOD), s) for s in infl.on_off(((t, v is True) for t, v in changes), until)]
    for state, prop in ((SIGHTS, "CharMoveComp.bAimDownSights"), (BLEEDING, "bIsBleeding")):
        out += [infl.row(state, s) for s in infl.on_off(((t, v is True) for t, v in props.get(prop, ())), until)]
    tired = ((t, v / FULL) for t, v in props.get("Stamina", ()) if isinstance(v, (int, float)) and not isinstance(v, bool))
    out += [infl.row(STAMINA, s, level=s.value) for s in infl.steps(tired, 0.1, off=1.0, until=until)]
    return out


def check(rows: Iterable[dict[str, Any]], players: bool) -> dict[str, Any]:
    """`selfCheck.influences`; a player's stamina is not sent, only a bot's."""
    got = infl.check(rows, NEVER)
    if players:
        got["notRecorded"].append("stamina")
        got["note"] = "stamina: of bots only"
    return got
