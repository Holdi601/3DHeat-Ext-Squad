"""The table's `vehicle`, `type` and `role`: what each row is, in words 3DHeat's figures read (synthetic only)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from heat3d_ext_squad import output
from heat3d_ext_squad.squad import Match, role_of, type_of
from heat3d_ext_squad.stream import Actor


@pytest.mark.parametrize("path,name,heli,want", [
    ("/Game/Blueprints/Soldiers/ABC/BP_Soldier_ABC_Medic.BP_Soldier_ABC_Medic_C", "BP_Soldier_ABC_Medic", False, "Soldier"),
    ("/Game/Blueprints/AI/SquidBots/SQSquidBot.SQSquidBot_C", "SQSquidBot", False, "Soldier"),
    # Only the actor's own name known (`Default__..._C`): a soldier still by its name, anything else unknown.
    ("Default__BP_Soldier_ABC_Rifleman1_C", "BP_Soldier_ABC_Rifleman1", False, "Soldier"),
    ("Default__BP_Truck_X_C", "BP_Truck_X", False, ""),
    ("/Game/Vehicles/Truck_X/BP_Truck_X.BP_Truck_X_C", "BP_Truck_X", False, "Vehicle"),
    # A vehicle's turrets and weapons live a folder deeper: no vehicle of their own.
    ("/Game/Vehicles/Truck_X/Turrets/BP_Truck_X_Turret.BP_Truck_X_Turret_C", "BP_Truck_X_Turret", False, ""),
    ("/Game/Vehicles/Truck_X/Weapons/BP_Gun_X.BP_Gun_X_C", "BP_Gun_X", False, ""),
    # A helicopter: it flew through the helicopter movement component, or its name says one.
    ("/Game/Vehicles/Rotor_X/BP_Rotor_X.BP_Rotor_X_C", "BP_Rotor_X", True, "Helicopter"),
    ("/Game/Vehicles/Loach_X/BP_Loach_Scout.BP_Loach_Scout_C", "BP_Loach_Scout", False, "Helicopter"),
    ("/Game/Vehicles/UH60_X/BP_UH60M_Green.BP_UH60M_Green_C", "BP_UH60M_Green", False, "Helicopter"),
    ("/Game/Vehicles/RHIB/BP_RHIB_Green.BP_RHIB_Green_C", "BP_RHIB_Green", False, "Boat"),
    ("/Game/Vehicles/Emplaced_Gun_X/BP_EmplacedGun_X_Tripod.BP_EmplacedGun_X_Tripod_C", "BP_EmplacedGun_X_Tripod", False,
     "Static weapon"),
    ("/Game/Vehicles/Emplaced_M0mortar/BP_M0mortar.BP_M0mortar_C", "BP_M0mortar", False, "Mortar"),
    ("/Game/Gameplay/Deployables/Emplacements/BP_Gun_Tripod.BP_Gun_Tripod_C", "BP_Gun_Tripod", False, "Static weapon"),
    ("/Game/Gameplay/Deployables/Emplacements/BP_m0mortar_Deployable.BP_m0mortar_Deployable_C",
     "BP_m0mortar_Deployable", False, "Mortar"),
    ("/Game/Gameplay/Deployables/AmmoCrates/BP_Ammocrate_ABC.BP_Ammocrate_ABC_C", "BP_Ammocrate_ABC", False, "Deployable"),
    ("/Game/Blueprints/Items/Rifles/BP_Rifle_X.BP_Rifle_X_C", "BP_Rifle_X", False, "Item"),
    ("/Game/Blueprints/Placeable/BP_PopUp_Target.BP_PopUp_Target_C", "BP_PopUp_Target", False, "Placeable"),
    ("/Script/Squad.SQPlayerState", "SQPlayerState", False, ""),
])
def test_type_of(path, name, heli, want):
    assert type_of(path, name, heli) == want


@pytest.mark.parametrize("name,want", [
    ("BP_Soldier_ABC_SL", "leader"),
    ("BP_Soldier_ABC_SL_Pilot_01", "leader"),
    ("BP_Soldier_ABC_Medic", "medic"),
    ("BP_Soldier_ABC_AutomaticRifleman2", "mg"),
    ("BP_Soldier_ABC_MachineGunner", "mg"),
    ("BP_Soldier_ABC_LAT", "at"),
    ("BP_Soldier_ABC_HAT", "at"),
    ("BP_Soldier_ABC_Grenadier", "gl"),
    ("BP_Soldier_ABC_Marksman", "marksman"),
    ("BP_Soldier_ABC_Sniper", "sniper"),
    ("BP_Soldier_ABC_CombatEngineer", "engineer"),
    ("BP_Soldier_ABC_Sapper", "engineer"),
    ("BP_Soldier_ABC_Pilot", "pilot"),
    ("BP_Soldier_ABC_Crewman", "crewman"),
    ("BP_Soldier_ABC_Rifleman7", "rifleman"),
    ("BP_Soldier_ABC_Raider", ""),
    ("SQSquidBot", ""),
    ("BP_Truck_X", ""),
])
def test_role_of(name, want):
    assert role_of(name) == want


def _actor(guid: int, path: str) -> Actor:
    return Actor(guid=guid, channel=guid, opened=0.0, path=path)


def _match() -> Match:
    actors = {
        1: _actor(1, "/Game/Vehicles/Tank_X/BP_Tank_X.BP_Tank_X_C"),
        2: _actor(2, "/Game/Vehicles/Tank_X/Turrets/BP_Tank_X_Turret.BP_Tank_X_Turret_C"),
        3: _actor(3, "/Game/Vehicles/Tank_X/Weapons/BP_Coax_X.BP_Coax_X_C"),
        4: _actor(4, "/Game/Blueprints/Soldiers/ABC/BP_Soldier_ABC_Medic.BP_Soldier_ABC_Medic_C"),
        5: _actor(5, "/Game/Blueprints/Items/Rifles/BP_Rifle_X.BP_Rifle_X_C"),
        6: _actor(6, "/Game/Vehicles/Rotor_X/BP_Rotor_X.BP_Rotor_X_C"),
        7: _actor(7, "/Game/Vehicles/Rotor_X/BP_Rotor_X.BP_Rotor_X_C"),
        9: _actor(9, "/Script/Squad.SQPlayerController"),
    }
    props = {
        # The gun is on the turret; the turret on the tank, and owned by a player's controller once someone sits in it.
        3: {"AttachParent": [(0.0, {"guid": 2})], "Owner": [(0.0, {"guid": 2})]},
        2: {"AttachParent": [(0.0, {"guid": 1})], "Owner": [(0.0, {"guid": 1}), (5.0, {"guid": 9})]},
        5: {"Owner": [(0.0, {"guid": 4})]},
    }
    # The parse's owner map ends on what each last named: the turret's controller.
    owner = {3: 9, 2: 9, 5: 4}
    return Match(name="m", replay=None, stats=None, players={}, teams={}, squads={}, actors=actors, tracks={},
                 owner=owner, soldier_player={}, props=props, helis={6})


@pytest.mark.parametrize("event,entity,pawn,want", [
    ("vehicle", 1, "BP_Tank_X", ("BP_Tank_X", "Vehicle", "")),
    ("position", 4, "BP_Soldier_ABC_Medic", ("", "Soldier", "medic")),
    # A shot: what carries the weapon - the tank through its turret, the soldier holding the rifle.
    ("fire", 3, "BP_Coax_X", ("BP_Tank_X", "Vehicle", "")),
    ("fire", 5, "BP_Rifle_X", ("", "Soldier", "medic")),
    # A parked helicopter of a class another one flew as.
    ("spawn", 7, "BP_Rotor_X", ("BP_Rotor_X", "Helicopter", "")),
    # No actor: by the pawn's name.
    ("position", -1, "SQSquidBot", ("", "Soldier", "")),
    ("fire", -1, "BP_Rifle_X", ("", "", "")),
])
def test_label(event, entity, pawn, want):
    row = {"event": event, "entity": entity, "pawn": pawn}
    _match().label(row)
    assert (row["vehicle"], row["type"], row["role"]) == want


def test_table_has_the_columns():
    rows = [{"time": 0.0, "x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0, "speed": 0.0, "player": "a", "team": 1,
             "faction": "", "squad": -1, "event": "vehicle", "pawn": "BP_Tank_X", "seat": "", "vehicle": "BP_Tank_X",
             "type": "Vehicle", "role": ""},
            # A row made without them (an older caller) gets them empty.
            {"time": 1.0, "x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0, "speed": 0.0, "player": "b", "team": 2,
             "faction": "", "squad": -1, "event": "position", "pawn": "BP_Soldier_X", "seat": ""}]
    t = output.table(SimpleNamespace(name="m"), rows)
    for c in ("vehicle", "type", "role"):
        assert c in output.HINTS["columns"]["extra"]
        assert str(t.schema.field(c).type) == "dictionary<values=string, indices=int32, ordered=0>"
    assert t.column("vehicle").to_pylist() == ["BP_Tank_X", ""]
    assert t.column("type").to_pylist() == ["Vehicle", ""]
