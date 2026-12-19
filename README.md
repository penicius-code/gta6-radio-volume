# RadioVolume

![RadioVolume: numpad keys for the radio's volume](docs/media/banner.png)

Numpad keys for GTA VI's radio volume: **Numpad −** quieter, **Numpad +** louder (never above the game's own level), **Numpad .** off and back. A small helper that runs beside the game.

Version 1.0.0 | In use since 2026-12-16 (VODKA, game build 1.0.2.1)

**Download:** [latest release](https://github.com/penicius-code/gta6-radio-volume/releases/latest)

> Unofficial fan-made tool, single-player only. Not affiliated with or endorsed by Rockstar Games or Take-Two Interactive. No game files are included.

## Install

1. Install [Python 3](https://www.python.org/downloads/) (3.10 or newer, with the `py` launcher, which the installer sets up by default).
2. Unzip the release into any folder.
3. Run `start-radiovol.cmd`, before or after starting the game. In game, use the keys with NumLock on.

`stop-radiovol.cmd` puts the radio back to the game's own level and ends the helper. To remove it, stop it and delete the folder.

## Good to know

- Levels: 0, −3 … −30, −36, −42, −50 dB, off. A held key repeats, and the level is kept between game starts (`data\level.json`).
- It lowers the music of every radio station (car, shops, clubs). DJ talk, adverts and mission music keep their volume.
- It works only on game build 1.0.2.1 and checks that before writing anything. It never touches saves, settings or game files, and loads nothing into the game.
- To start it with Windows, have Task Scheduler run `pyw -3 -I <folder>\radiovol.py --stay` at logon. It then waits for every game start.

How it works and what keeps it safe: [docs/TECHNICAL.md](docs/TECHNICAL.md).

MIT licence ([LICENSE](LICENSE)); credits in [NOTICE.md](NOTICE.md). Built with AI assistance (Claude); designed, tested and maintained by me.
