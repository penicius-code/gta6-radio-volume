# Credits and notices

RadioVolume is under the MIT licence (`LICENSE`). It was written on 2026-12-16.

- **The radio's memory layout** (the radio manager pointer, the station list, a station's decks, the music deck's type
  and its volume at `deck + 0x210`) and the five game functions used for the build check come from
  [Ember-ReD/ViceRadio](https://github.com/Ember-ReD/ViceRadio) (AGPL-3.0), which sets the same field for its own
  stations.
  - They were read back from the running game before use.
  - Only these addresses and offsets are used. No ViceRadio code is used or included.

Grand Theft Auto, GTA and Vice City are trademarks of Take-Two Interactive Software, Inc. RadioVolume is an unofficial
fan project, not affiliated with or endorsed by Rockstar Games or Take-Two Interactive. No game files or game assets are
included.
