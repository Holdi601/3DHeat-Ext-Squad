---
title: Shots, hits and near misses
nav_order: 5.5
---

# Shots, hits and near misses

A demo tells where every shot left and which way. For players' shots it also tells where they ended. From that the
table has, beside `fire`:

- **`impact`**: where a shot ended, on the shooter's row. `reason` is `hit` on a person or something that can be damaged,
  else `ground` (which includes walls); `detail` names the surface and the object.
- **`hit`** at a person: struck by the shot of `other`, with `weapon`, where it struck.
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
| `missNear` | `missDistance` as a share of 1 m, at most 1: "near" |
| `missCalc` | 1: the shot's end was worked out, not recorded |
| `closeX/Y/Z`, `impactX/Y/Z` | the path's nearest point; where the shot ended, where the demo says so |
| `burst` | one shooter's shots at one person with gaps under 2 s share a number |

Rows go up to 10 m. They are good to about 0.3 m: shots meet the persons they struck within 0.11 m to the side, and a
running person is known about eight times a second. Shots at one's own side give no rows.

## Players' shots and bots' shots

**A player's shot** carries what it met, in order, and where it ended. The path between is the straight line with the
fall of the bullet put in (measured on 270 shots). A rocket's or shell's end counts from the origin of what it struck; for
the ground that origin follows from three or more launches of the same demo, otherwise the shot has no `impact`.

**A bot's shot** carries its muzzle and direction only. It is followed along its direction to the person of the other side
it pointed at most nearly (within 8 degrees and 200 m), and 5 m on. Those rows have `missCalc` 1. What to know about them:

- A wall in between is not seen. That bots shoot at whom they can see bears the rows out: on a match of bots, one in eight
  of the persons such a line ran through within 80 m died within 0.6 s, of those it passed at 1 to 2 m one in a hundred.
- A line that runs through a person most likely struck them. The demo does not say, so it is neither a `hit` nor a near miss;
  `selfCheck.aim.through` counts those shots.

## What is not there

- **Where a player aimed.** The recorded direction already has the weapon's spread in it, so there is no line from the
  place aimed at to the place hit. The place a bot aims at is in the demo (the entities sidecar keeps it), but it lay 16
  degrees off its shots (the median), so it is not shown as their aim.
- **Near misses of vehicles.** Their sizes are not in the demo.
- **Grenades' throws of bots.**

## What is counted

`selfCheck.aim` in the match document: `shots`, `ends` (with a recorded or worked-out end), `endUnknown`, `sideUnknown` (the
shooter's side is not known: no near misses), `atNobody` (a shot without an end that pointed at nobody), `through`, `struck`
(persons hit), `nearMisses`, `calculated`, `nearKinds`, and the limits `near`, `nearLimit`, `nearAccuracy`, in metres.
