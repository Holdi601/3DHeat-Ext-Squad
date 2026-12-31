---
title: What helped or hindered a shot
nav_order: 5.7
---

# What helped or hindered a shot

The table has a row `influence` for every state of a soldier that a demo holds and that matters while they shoot: from when to
when (`inflFrom`, `inflTo`, empty while it was still on when they died or the demo ended). 3DHeat shows them at the unit and on
a shot's card; the columns are the same in every converter.

| `inflId` | Of | What |
|---|---|---|
| `crouched`, `prone` | players, bots | the stance |
| `deployed` | players, bots | the bipod is down |
| `ads` | players | through the sights |
| `bleeding` | players | from a wound until it is bandaged |
| `stamina` | bots | how much is left, 0 to 1 (`inflLevel`), in steps of 0.1; full stamina has no row |

`inflEffect` is 1 where Squad's makers say publicly that a state helps: a player's sights line up faster crouched, and fastest
prone or with the bipod down. By how much, no demo says, so no size is given. For everything else it is 0: not said. The bots of
the seeding layers are a program of their own, so for them it is always 0.

**Not in a demo:** suppression, a player's stamina and held breath, recoil and sway: the player's own PC works them out.
`selfCheck.influences` in the match document counts the rows and names what is missing.
