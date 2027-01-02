---
title: Shots, hits and near misses
nav_order: 5.5
---

# Shots, hits and near misses

A demo tells where every shot left and which way. For players' shots it also tells where they ended. From that the
table has, beside `fire`:

- **`impact`**: where a shot ended, on the shooter's row. `reason` is `hit` on a person or something that can be damaged,
  else `ground` (which includes walls); `detail` names the surface and the object.
- **`hit`** at a person: struck by the shot of `other`, with `weapon`, where it struck and what it did: [Wounds](wounds.md).
- **`nearmiss`**: a person of the other side whom a shot narrowly missed. The row stands where that person was.

3DHeat draws them as heat on the map and around the person: [Near misses](https://holdi601.github.io/3DHeat/near-misses.html).

## The columns of a near miss

| Column | What |
|---|---|
| `other`, `weapon`, `fromX/Y/Z` | who fired, with what, from where |
| `missDistance` | metres between the shot's path and the person's body (a box by stance) |
| `missRight`, `missUp`, `missFwd` | metres: where it passed, seen from the person: to their right, above their middle, in front of them |
| `missKind` | `beside`, `over`, `under`, `short` (it struck the ground before them), `cover` (something else stopped it first) |
| `missRole` | `target`: the person it was nearest to; `bystander`: the others |
| `missNear` | `missDistance` as a share of 0.5 m (rockets, shells and launched grenades: 10 m), at most 1: "near" |
| `missCalc` | 1: the shot's end was worked out, not recorded |
| `missLevel` | 0 on a bot's shot: no map was asked whether a wall stood in its way (see below) |
| `closeX/Y/Z`, `impactX/Y/Z` | the path's nearest point; where the shot ended, where the demo says so |
| `burst` | one shooter's shots at one person with gaps under 2 s share a number |

Rows go up to 2 m (rockets, shells and launched grenades: 50 m). They are good to about 0.3 m: shots meet the persons they struck within 0.11 m to the side, and a
running person is known about eight times a second. Shots at one's own side give no rows. 3DHeat counts situations: a burst
at one person counts once.

## Players' shots and bots' shots

**A player's shot** carries what it met, in order, and where it ended. The path between is the straight line with the
fall of the bullet put in (measured on 270 shots). A rocket's or shell's end counts from the origin of what it struck; for
the ground that origin follows from three or more launches of the same demo, otherwise the shot has no `impact`.

**A bot's shot** carries its muzzle and direction only. Where it struck a player, the game's report of that hit tells
where it ended ([Wounds](wounds.md#whose-shot-it-was)). Every other is followed along its direction to the person of the other side
it pointed at most nearly (within 8 degrees and 200 m), and no further. Those rows have `missCalc` 1. What to know about them:

- **Walls.** The demo holds no walls, and bots shoot at people behind them: measured by the wounds that follow, about half
  of their shots end in cover. So a bot's near miss is written only where its way was open: somebody walked along all of it
  during the match (where people walk there is no wall), or the same bot wounded the same person within a second. By the
  wounds, about four in five of those ways were really open. The rest is not guessed at; `selfCheck.aim.wayUnknown`
  counts it. Near misses through windows and across roofs, where nobody walked, are therefore missing.
- **Through somebody.** A line that runs through a person struck them, or something before them. The demo does not say, so it
  is neither a `hit` nor a near miss; `selfCheck.aim.through` counts those shots.

## Who killed whom

The demo reports each wound of a player: when, how much and by what (`reason` on `wounded` and `death`: `bullet`, `fragments`,
`explosion`, `fall`, `bled out or gave up`; `detail` is the game's own name for it). Who dealt it the server leaves out.

A `wounded` or `death` row names a shooter (`other`, `weapon`) where the bullet reported in that moment lies on one recorded
shot's line ([Wounds](wounds.md#whose-shot-it-was)), or where a player's shot is recorded as striking that person in
the moment they fell, by one shooter only, and no bot's shot ran through them just then. All others name nobody.
`selfCheck.aim.killersKnown` counts the deaths with a name.

## What is not there

- **Where a player aimed.** The recorded direction already has the weapon's spread in it, so there is no line from the
  place aimed at to the place hit. The place a bot aims at is in the demo (the entities sidecar keeps it), but it lay 16
  degrees off its shots (the median), so it is not shown as their aim.
- **Near misses of vehicles.** Their sizes are not in the demo. Where a vehicle was hit is there (`hit`).
- **Grenades' throws of bots.**

## What is counted

`selfCheck.aim` in the match document: `shots`, `ends` (with a recorded or worked-out end), `endUnknown`, `sideUnknown` (the
shooter's side is not known: no near misses), `atNobody` (a shot without an end that pointed at nobody), `through`, `wayUnknown`,
`struck` (persons hit), `struckBy` (with the shooter), `struckWhere` (with the body part), `reported` (hits the game reported on
players), `reportedShots` (bullets among them), `reportedShotsKnown` (those whose shot was found), `killersKnown`, `nearMisses`, `situations`, `calculated`, `walls` (whether a map was asked: no), `nearKinds`, and the limits `near`, `nearLimit`, `nearAccuracy`, in metres.
