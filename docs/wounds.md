---
title: Wounds
nav_order: 5.6
---

# Wounds

Every hit on a person is a `hit` row on the person struck: what it did, where on the body, and who fired, as far as the
demo says.

| Column | What |
|---|---|
| `damage` | the damage the game reported for a player; for a bot the health it lost |
| `healthBefore`, `health` | the person's health before the hit and after it |
| `other`, `weapon`, `fromX/Y/Z` | who fired, with what, from where |
| `Distance` | metres from the muzzle to the place struck |
| `hitBone` | the bone struck, as the game names it (`Bip01_Head`, `Bip01_Spine2`, `Bip01_L_Thigh`...) |
| `x`, `y`, `z` | the place struck; where that is not known, the person's own |
| `hitLocalX/Y/Z` | the place struck on the body, metres: forward, up from the ground, to the right |
| `hitDirX/Y/Z` | the way the bullet flew, seen from the body in the same order |
| `reason`, `damageKind` | `bullet`, `fragments`, `explosion` or `fall`; the same in the words 3DHeat's damage view has for every game |
| `detail` | the weapon, or the game's own name of the damage |

What is not known is empty. Nobody is named because they stood near.

## Players and bots

**A player's soldier** carries the game's report of its last hit, sent anew with every hit: the damage, its kind and, for a
bullet, the engine's own hit result with the place, the bone and the last metres of the bullet's way.

**A bot** carries no such report. The demo has its health, so every hit on it has a row with the damage and the health
left. Where on the body, and by whom, is there only when a player's shot struck it.

Giving up and bleeding out are no hits: they end a `wounded` with a `death`, as before.

## Whose shot it was

The server leaves the attacker out of the report. But the demo holds every shot of every player and bot with its muzzle
and direction, and the report holds the end of the bullet's way. So the shot can be found again: it is the one whose
line runs through the place struck, points the same way and was fired just before.

Measured on a demo with seven reported bullets, from 3 to 64 m: each lay within 0.6 cm and 0.04 degrees of one shot, and
the next nearest shot was 24 cm or more away. All seven shooters were found. The reader allows 3 cm, 0.03 cm more for
every metre flown, and 0.3 degrees; where the shots of two people fit, or none does (a bullet that glanced off something
first), nobody is named. `selfCheck.aim` counts both (`reportedShots`, `reportedShotsKnown`).

## Blasts

For a grenade, a rocket or a shell the report holds the blast's middle and its reach. It is an `explosion` row of nobody's at
that place, with `blastInner` (full damage up to there) and `blastOuter` (none beyond), in metres. Only blasts that hurt a
player are there. Who caused one is known only when it was the person hurt: then `other` is their own name.

Falls are `hit` rows too (`reason` `fall`), at the ground they fell on.
