# Changelog

## 0.10.0

- **See where you were hit, by whom and with what.** Every bullet that hit a player has its body part, its damage, the
  health that was left, the shooter and the weapon. Before, no bot was ever named for a wound. Convert older matches
  again to get it.
- **Every death of a bot is there.** One in three was missing: those left with exactly no health.
- **See what helped or hindered a shot.** Crouched, prone, bipod down, through the sights, bleeding, and how much stamina a
  bot had left: from when to when, for every soldier. A demo does not hold suppression, a player's stamina or recoil. Convert
  older matches again to get it.

## 0.9.0

- **See where the shots went.** Where a shot ended, whom it hit and whom it narrowly missed. A bot's near miss is
  only shown where the way was surely free, so some are missing. Needs 3DHeat 0.3.0 to be shown; convert older
  matches again to get it.
- **Bots belong to their team and carry their real weapon.** A shot also keeps its shooter's name when the shooter
  dies later.
- **Every conversion tells you whether it is complete.** It looks for missing players, impossible positions, missing
  kills and a missing end, and says what is not right.
- **Converted matches show up in the Library by themselves.** A folder you chose yourself stays as it is, and
  matches converted before stay where they are.
- **Coming from 0.8.0 or older:** updating inside the old program does not work on Windows. Close it, click the file
  that ends in `windows-x64.zip` under **Assets** on this page, unpack it into a new folder and start it from there.
  Your settings stay. You do this only once: after that, updates install themselves. If you use the 3DHeat app, it
  updates its tools for you.

### Details

- A soldier who was revived is hit and narrowly missed again: his `hit` and `nearmiss` rows go on after he is up.
- Where the shots went: `impact` rows where a player's shot ended (and on what), `hit` rows at the persons it struck,
  with the shooter, and `nearmiss` rows at everybody of the other side a shot narrowly missed: how far, on which side,
  over, under, short or beside. The bots' shots are read too; the demo does not say where those ended and holds no walls,
  so a bot's near miss is worked out, and written only where its way was open: people walked along it, or it wounded
  that person within the same second (docs/aim.md).
- Bots have their team and faction, and their shots name the real weapon.
- A shot keeps its shooter's name and team when the shooter dies later: before, such shots carried the weapon's name.
- Every conversion checks itself: are all people of the replay there, inside the map, moving at a plausible speed,
  for the whole length, with their kills and the winner? The answer, `good` or `incomplete` with the reason, is in the
  table's footer (`heat3d_check`), in the match document (`selfCheck.check`) and on one `HEAT3D_CHECK` line per file
  (https://github.com/Holdi601/3DHeat/blob/main/docs/converters.md#the-verdict).
  With `--json` it is the line's `check`.
- An extract that writes an empty or broken .glb (or any other empty file) is no longer recorded as
  installed: the map fails with "<file>: empty or broken glTF, not installed", and the status shows such a
  file already in the levels folder as `changed`, so the program offers to extract it again.
- A check for new maps reads a game's item lists and hashes its big archives again only when the game or the tool changed,
  and no longer holds the PC up while it runs.
- Converted matches go to the 3DHeat library's own folder for the game by default, so they show up in the Library by
  themselves. Matches converted before stay where they are.

## 0.8.0

- How a soldier stands is read: `stance` (`stand`, `crouch`, `prone`, `down` while wounded), `airborne` (jumping or
  falling) and `aiming` (players only) on every row of a soldier on foot, players and bots. 3DHeat's figures crouch,
  lie down and jump by them.
- The columns are the same in every 3DHeat converter: https://github.com/Holdi601/3DHeat/blob/main/docs/stances.md

## 0.7.0

- Every match is named by what it is: `<Map>/<Map>_<Mode>_<Type>[_<Event>-<Year>][_<TeamA>-vs-<TeamB>]_[<date>-]<id>`, for example
  `Narva/Narva_RAAS_Layer-v1_2026-11-20-match.parquet`. Sorted by name, the matches that belong together
  stand together, so a group is picked and loaded in one go. `_` stands only between the fields; what a file does not say is
  `unknown-mode` or `unknown-type`, never a guess; event and teams are there only when the file names them.

## 0.6.2

- The insurgents' Raider kit reads as `raider` (a player's class and a bot's role settings); 3DHeat draws it
  as its own figure, and Squad's `pilot` role as a helicopter pilot.
- Matches converted before 0.6.2 read the Raider kit as a plain soldier: 3DHeat offers to convert them again.

## 0.6.1

- Bots (the AI a seeding layer fills a server with) get their role too: the role settings each bot names
  (`ABC_AR_01`, `ABC_LAT_02`, `ABC_SL_03`...) give `mg`, `at`, `leader`, `medic`, `gl`, `marksman`... as a player's
  class does. Before, every bot's role was empty. `AR` (automatic rifleman) reads as `mg`, `Recruit` as `rifleman`.
- A soft reference to an asset (one bit, then its path) decodes to the path in the match document and sidecar.
- Matches converted before 0.6.1 have empty bot roles: 3DHeat offers to convert them again.

## 0.6.0

- Every row says what it is about in three new columns 3DHeat's figures read: `vehicle` (the class of the
  vehicle, helicopter, emplacement or deployable; for a shot the one the weapon is mounted on), `type`
  (`Soldier`, `Helicopter`, `Boat`, `Vehicle`, `Mortar`, `Static weapon`, `Deployable`, `Item`, `Placeable`;
  for a shot what carries the weapon) and `role` (a soldier's role: `leader`, `medic`, `mg`, `at`...).
- The type comes from the folder the actor's class lives in; a helicopter by its own movement component (a
  parked one by its class having flown in the demo), else by its name.
- Matches converted before 0.6.0 lack the new columns: 3DHeat converts them again.

## 0.5.0

- Every row says which side of the map its team plays (`mapSide` 1 / 2, `mapSideFrom`), found from where the two
  teams' soldiers first appear: the same team assignment in Excel, Python or 3DHeat, the same map end in every match.
- The match document's `selfCheck.mapSide`: rows per side, and the team number of side 1 and of side 2.

## 0.4.0

- `plugin.json`: the manifest 3DHeat's Games page reads to know what this tool does, which games it is
  for and how to call it. The release archive carries it and the tool's icon (`icon-64.png`) beside the
  program.
- The shared app (3DHeat extractor kit) with new-content detection: `status --json` reports content
  entries and the install's new items beside the maps, and `check-new [--json] [--auto-extract]` is the
  unattended check that skips the game while it runs or updates and extracts only what is new (never
  replaces files).
- Outputs made before the extract record (`.heat3d-extract.json`) existed are no longer all called
  outdated: when every output is newer than the game files it was made from it counts as current
  (`"untracked": true` in `status --json`), otherwise outdated.
- Matches converted by 0.3.0 stay current (`currentFrom` in `plugin.json`): this release does not
  change the converted output, so 3DHeat does not convert them again.

## 0.3.0

- Its own icon: the 3DHeat cube with a text badge for its game (letters in 3DHeat's colours), as the
  program, window, taskbar and docs icon.
- A new window: the 3DHeat look in dark and light (follows the system, switchable), the logo and
  icon, sharp at any display scaling. Four steps: find the game (each requirement with its fix),
  choose (maps ticked when there is something to do, filters, search; jobs with their fields
  inline), work (progress, time left, cancel), done (open in 3DHeat, open the output folder, and
  for a failure what went wrong and what to do, copy details, report a problem).
- No console window on Windows: the program is a window program. From a terminal it still prints
  as before; `heat3d-squad-cli.cmd` beside it waits for it in a terminal and passes its exit code.
- The update offer in the same look: Update now / Later / Skip this version, and "Update
  automatically" from the dialog.
- CI draws every page and dialog of the window (on Linux under a virtual display) and checks the
  Windows build is a window program.
- `heat3d-squad convert <replay>... -o <out> [--progress-json]` and `heat3d-squad info <replay> --json` (what the
  replay says about its match, read from its header without converting it), the same verbs in every
  3DHeat replay reader; the old command lines work as before.

## 0.2.0

- A standalone program for Windows and Linux (no Python needed), built by CI with a `SHA256SUMS` file. Without
  arguments it opens a window: a Squad server found through Steam and its demo folder (or one you choose), the
  demo conversion into the viewer's matches folder, and updates. `--check --json` and `status --json` for
  scripts; demos hold matches, not maps, so `extract` has nothing to extract.
- Updates ask first (update now / later / skip this version) unless automatic updates were chosen
  (`--auto-update`, the window's checkbox, or `HEAT3D_AUTO_UPDATE=1`).

## 0.1.0

- Squad server demos (`.replay`) into a heatmap table and a match document.
- Everything a demo holds: bots, health, wounds, revives, deaths, vehicles,
  deployables, seats, shots and vehicle hits.
- Nothing lost: a completeness self-check and two raw sidecars.
- `--flat`, `--json`, `--version`.
- Installs with one pip line from the release zip, no Git needed; a pip install knows its version and updates itself with pip when a newer release is out.
- README: a quick start for new users.

## Docs

Where each feature is documented
([holdi601.github.io/3DHeat-Ext-Squad](https://holdi601.github.io/3DHeat-Ext-Squad/)):

| Feature | Page |
|---|---|
| Installing, a first run | [Before you start](docs/before-you-start.md) |
| Recording a demo on the server | [Recording a demo](docs/recording.md) |
| The command and its options (`-o`, `--flat`, `--json`, `--version`) | [Converting demos](docs/converting.md), [Command reference](docs/cli-reference.md) |
| The table: columns and events | [The table](docs/output-table.md) |
| The match document, the sidecars, the self-check | [The match document and sidecars](docs/output-match.md) |
| How a demo is read, and how it was checked | [How a demo is read](docs/how-it-works.md) |
| What is not read, game updates, personal data, licence | [Limits, updates and terms](docs/limits.md) |
| Release checklist for the docs | [Maintaining these docs](docs/maintaining.md) |
