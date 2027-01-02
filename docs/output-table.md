---
title: The table
nav_order: 4
---

# The table: `<demo>.parquet`

One row per sample or event. A sample is taken whenever the server replicated
the actor's movement, up to 8 times a second (the demo's recording rate)
while it moves.

![The first rows of a synthetic demo's table](assets/img/table.svg)

## Columns

| Column | What it is |
|---|---|
| `time` | seconds since the recording started |
| `x`, `y`, `z` | position in Unreal units (centimetres), Z up; a person's is the middle of their body, 90 cm over the ground (60 for a player who crouches, 30 for one who lies; a bot's stays at 90) |
| `dirX`, `dirY`, `dirZ` | where a soldier looks: the body's yaw and the view's pitch, as a unit vector (a vehicle's: level) |
| `yaw`, `pitch` | the same in degrees; `pitch` up from the horizon, soldiers only |
| `health` | the soldier's, bot's or vehicle's health at that moment, where the server sent it (a soldier's falls below 0 while wounded) |
| `stance` | how a soldier on foot holds themselves: `stand`, `crouch`, `prone`, or `down` (wounded, lying where they fell); empty in a vehicle and on events |
| `airborne` | 1 while a soldier jumps or falls, else 0 |
| `aiming` | 1 while a player aims through the sights, else 0; empty for bots, whose demo does not say it |
| `speed` | the replicated speed, cm/s |
| `player` | the player's name; `bot <id>` for a bot; for a vehicle or deployable nobody owns, its class; for a shot from a vehicle's weapon, the player seated on that vehicle |
| `team`, `faction` | Squad's team number (1, 2) and its faction setup, **at that moment**: players can change sides |
| `squad` | the squad number, -1 when not in one |
| `mapSide` | the side of the map the row's team plays this match: 1 or 2, by where the two teams' soldiers first appear (their main bases), the same map end in every match of a map; 0 for a row of no team (a bot without one, a vehicle's or deployable's own rows) or a match without two teams. A team number keeps its side all match; the rule: [map side](https://github.com/Holdi601/3DHeat/blob/main/docs/map-side.md) |
| `mapSideFrom` | how `mapSide` was found: `spawn`, or `unknown` (`mapSide` 0) |
| `event` | what the row is (below) |
| `pawn` | the soldier blueprint (`SQSquidBot` for a bot), the vehicle, or for `fire` the weapon |
| `seat` | for a turret or passenger seat, the seat's own pawn |
| `vehicle` | the class of the vehicle, helicopter, emplacement or deployable the row is about (as `pawn` names it); for `fire` the one the weapon is mounted on; empty for a soldier |
| `type` | what the row is about: `Soldier` (bots too), `Helicopter`, `Boat`, `Vehicle`, `Mortar`, `Static weapon` (an emplacement), `Deployable` (crates, repair stations, sandbags...), `Item`, `Placeable`; for `fire` what carries the weapon (the soldier or the vehicle); empty when unknown. From the folder its class lives in, a helicopter by its own movement |
| `role` | a soldier's role, from its class (a bot's from the role it was given): `leader`, `medic`, `mg`, `at`, `gl`, `sniper`, `marksman`, `engineer`, `pilot`, `crewman`, `raider`, `rifleman`; empty for a role none of these words names |
| `detail` | for `fire` the weapon's call that placed the shot, for `hit` the damage type (at a person the weapon), for `impact` what was struck, for `removed` why the channel closed (`Destroyed`, `Dormancy`...) |
| `entity` | the actor the row is about (its net GUID): the `entity` of the sidecars' rows |
| `match` | the demo's name |

## Events

| `event` | On the row of | What |
|---|---|---|
| `position` | a soldier or bot on foot | a movement sample |
| `vehicle` | a soldier in a ground vehicle or helicopter | a sample at the vehicle's position |
| `wounded`, `revived`, `death` | soldiers and bots | where it happened; for players by what (`reason`, `detail`); by whom (`other`, `weapon`) only where a recorded shot struck them in that moment |
| `spawn`, `damaged`, `destroyed`, `removed` | vehicles, deployables, emplacements, crates, helicopters | where they were |
| `seat` | a player | took a seat |
| `fire` | the shooter | a shot: where it left, its direction as `yaw`/`pitch`/`dirX..Z` |
| `impact` | the shooter | where a shot ended; `reason` `hit` on a person or something that can be damaged, else `ground`; the surface and the object as `detail` |
| `hit` | the vehicle, or the person struck | a hit: where; at a person with what it did, and who fired: [Wounds](wounds.md) |
| `explosion` | nobody | the middle of a blast that hurt a player, with its reach: [Wounds](wounds.md#blasts) |
| `nearmiss` | a person of the other side | a shot narrowly missed them: [Shots, hits and near misses](aim.md) |

What helped or hindered a shot is no event and stands in a file of its own: [What helped or hindered a shot](influences.md).

How the events are read is in [How a demo is read](how-it-works.md#how-the-events-are-read).

## In the viewer

The Parquet footer carries reading instructions under the `heat3d` key: Z up,
no axis mirrored, unit scale 1, so the viewer needs no column mapping. Load
the table in the Heatmap tab; see the viewer's
[Getting data in](https://holdi601.github.io/3DHeat/getting-data-in.html)
and [Column mapping](https://holdi601.github.io/3DHeat/column-mapping.html).
