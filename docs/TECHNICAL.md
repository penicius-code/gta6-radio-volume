# RadioVolume: technical notes

Version 1.0.0, written on 2026-12-16 for GTA VI build 1.0.2.1 under VODKA. In use since then.

## Keys (game window in front)

| Key | What |
|---|---|
| Numpad − | Radio quieter: 0, −3, −6 … −30, −36, −42, −50 dB, off |
| Numpad + | Radio louder, up to the game's own level (never above it) |
| Numpad . (NumLock on) | Radio off, and back to the level before |

A held key repeats (first after 0.4 s, then every 0.15 s). The level is remembered between game starts in
`data\level.json` beside the script.

## Running it

- `start-radiovol.cmd` starts `radiovol.py` with no window, at below-normal priority.
  - Starting it twice does nothing (a named mutex).
  - It can start before or after the game, and ends by itself 60 s after the game (`vodka.exe`) and the launcher
    (`vodka-launcher.exe`) are both closed.
- `stop-radiovol.cmd` (`radiovol.py --stop`) asks the running helper to put the radio back to the game's own level and
  end.
- `--stay`: never end by itself; wait for the next game start (one process list every 3 s). Meant for a Task Scheduler
  task at logon.
- `--status`: read the game once and say what it found. Changes nothing.
- `--dry-run`: everything but the writing. With `--level -12 --seconds 60` it runs as a check without keys.
- `data\radiovol.log`: what it did (start, stop, each level change).

## Why a helper and not a ViceHook plugin

ViceHook's natives have none for the radio's or the music's volume, and a Lua mod can't reach anything else. A helper
beside the game needs neither a native nor a compiler.

## How it works

- Each radio station plays its songs through "decks", two per station for the crossfade. A deck has a volume in dB at
  `deck + 0x210`: 0 while a song plays, −100 while a deck waits.
- The game leaves that value alone while a song plays. It writes it only when a song fades out (about 0.5 to 2 s, down
  to −70) and when a waiting deck starts.
- The helper adds the chosen level to the game's value on every music deck, and adds it again whenever the game has
  written a new one. It looks at the stations heard now every 10 ms, and at all stations twice a second.
- At the game's own level it puts every deck back and then only watches the three keys.
- While a level is set it used about 2.5 % of one processor core in a 60 s measurement. At the game's own level it
  only reads the keys.

## What keeps it from doing harm

- **Build 1.0.2.1 only.** It checks the game image's build stamp (1794606036) and the first bytes of five game
  functions. If either differs, it ends without writing.
- **It writes one thing:** the 4-byte volume of a deck. Before each write it checks that the object is a music deck
  (its type pointer) and that the value there is a plausible volume.
- **It never raises a volume above the game's own.**
- It doesn't touch saves, settings or files of the game or of VODKA, and loads nothing into the game.
- The game process is opened with query, wait and memory read rights, plus memory write rights except in `--status`
  and `--dry-run`.
- **If it is killed instead of stopped,** the decks keep the lowered volume until the next song. The next start takes
  them over at the saved level instead of lowering them twice.

## Limits

- **Song changes:** during a fade-out the game writes the volume every frame, and the helper follows within 10 ms.
  Whether a short louder moment is audible at a song's end depends on when the game hands the value to its mixer; it
  is most likely at "off".
- **DJ talk, adverts and news** run through other parts of a station, with a different layout. They aren't changed,
  so they may stay at full volume.
- **Every station is lowered,** not only the car's: radios in shops, clubs and other cars too. Mission score and other
  music that isn't a radio station isn't affected.
- **Another game build switches it off** (see above). VODKA updates don't matter, because the game image stays the
  same.

## Tests

`py -3 -I tests\test_radiovol.py`: 28 tests against a fake game memory, so no game is needed. They cover:
- levels, fades and waiting decks;
- wrong object types, junk values and refused writes;
- putting decks back, the keys, and the saved level.

CI runs them on Windows with Python 3.10 and 3.13.

## Files

- `radiovol.py`: the helper.
- `start-radiovol.cmd`, `stop-radiovol.cmd`: start and stop.
- `tests\test_radiovol.py`: the tests.
- `data\` (created at the first start): `level.json`, `radiovol.log`, and a `stop` file used by `--stop`.
