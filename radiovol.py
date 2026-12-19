# Radio volume keys for GTA VI under VODKA (Xbox build 1.0.2.1 only).
#
#   Numpad -   radio quieter        Numpad +   radio louder (never above the game's own level)
#   Numpad .   radio off / back     (NumLock on)
#
# A helper beside the game, not a file in VODKA\mods: ViceHook's Lua mods have no native for the radio's volume.
# Each radio station plays its songs through "decks", and a deck has a volume in dB that the game leaves alone
# while a song plays and rewrites only while it fades one out. The helper adds the chosen level to that volume and
# adds it again whenever the game has written a new one. Level 0 puts every deck back and then touches nothing.
#
# The layout is what Ember-ReD/ViceRadio (AGPL-3.0) found for this build; it was read back from the running game on
# 2026-12-16 (README.md). Before anything is written the helper checks the game image's build stamp, five pieces of
# its code and, for every deck, the deck's type. A game it does not know is left alone.
#
# Run it with:  py -3 -I radiovol.py        (start-radiovol.cmd does, without a window)
#   --stop      asks the running helper to put the radio back and end (stop-radiovol.cmd)
#   --status    reads the game once and says what it found; changes nothing
#   --dry-run   everything but the writing (with --level -12 --seconds 60: a check without keys)
import ctypes
import json
import math
import os
import struct
import sys
import time

BUILD = 1794606036                      # PE time stamp of the 1.0.2.1 image, as ViceHook.log prints it
CODE = {                                # the first bytes of five game functions (ViceRadio's check)
    0x01984410: "41 56 56 57 53 48 83 ec",
    0x0242ECB0: "41 57 41 56 41 54 56 57",
    0x011743C0: "56 57 48 83 ec 28 48 89",
    0x011B0A90: "56 57 53 48 83 ec 20 48",
    0x0520AEF0: "56 31 c0 85 c9 74 4b 8b",
}
MANAGER = 0x0AB5CDF8                    # image offset of the pointer to the radio manager
LIST, COUNT, CURRENT = 0x40, 0x840, 0xF60
STATIONS_MAX = 256
STATION_DECK_COUNT, STATION_DECKS = 0x14, 0x20
STATION_BUS, NO_BUS = 0x61C, 0xFFFFFFFF        # a station that is heard somewhere has a bus
STATION_SIZE = STATION_BUS + 4                 # read in one piece: fewer calls, less processor time
DECKS_MAX = 6
DECK_VTABLE = 0x061DA120                # the music deck's type; a station's other parts are never written
DECK_VOLUME = 0x210

SILENT = -100.0                         # the game's own "not heard"
STANDBY = -90.0                         # a deck at or below this is waiting, silent: left as it is
LOUDEST = 24.0                          # a value outside SILENT*2..LOUDEST is not a volume: left as it is
LEVELS = [0, -3, -6, -9, -12, -15, -18, -21, -24, -27, -30, -36, -42, -50, SILENT]

KEY_QUIETER, KEY_LOUDER, KEY_OFF = 0x6D, 0x6B, 0x6E   # VK_SUBTRACT, VK_ADD, VK_DECIMAL
HOLD_FIRST, HOLD_NEXT = 0.40, 0.15      # a held key repeats
FULL_EVERY, FAST_EVERY = 0.5, 0.010     # seconds: every station; the stations heard now
WAIT_FOR_GAME = 60                      # seconds without the game and the launcher before the helper ends


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def wanted(game, level):
    """The volume a deck gets: the game's own plus the level."""
    if level == 0 or game <= STANDBY:
        return game
    return f32(max(game + level, SILENT))


def stepped(level, by):
    """The next level down (by = +1) or up (by = -1) the list, from any level."""
    at = min(range(len(LEVELS)), key=lambda i: abs(LEVELS[i] - level))
    return float(LEVELS[max(0, min(len(LEVELS) - 1, at + by))])


def level_text(level):
    return "off" if level <= SILENT else "the game's own level" if level == 0 else f"{level:+.0f} dB"


class Radio:
    """The game's radio through `memory`: read(at, size) -> bytes or None, write(at, data) -> bool."""

    def __init__(self, memory, base, dry=False):
        self.memory, self.base, self.dry = memory, base, dry
        self.held = {}      # deck -> (the game's volume, the volume written)
        self.hot = []       # the decks of the stations heard now
        self.writes = 0
        self.planned = {}   # dry run only: deck -> (the volume read, the volume it would get)

    def number(self, at, kind):
        raw = self.memory.read(at, struct.calcsize(kind))
        return struct.unpack(kind, raw)[0] if raw else None

    def known_game(self):
        return all(self.memory.read(self.base + at, 8) == bytes.fromhex(code) for at, code in CODE.items())

    def decks(self):
        """Every music deck as (deck, heard, volume); None while the game has no radio yet."""
        manager = self.number(self.base + MANAGER, "<Q")
        count = self.number(manager + COUNT, "<I") if manager else None
        if not count or count > STATIONS_MAX:
            return None
        stations = self.memory.read(manager + LIST, count * 8)
        current = self.number(manager + CURRENT, "<Q")
        if not stations:
            return None
        found = []
        music = struct.pack("<Q", self.base + DECK_VTABLE)
        for station in struct.unpack(f"<{count}Q", stations):
            whole = self.memory.read(station, STATION_SIZE) if station else None
            if not whole:
                continue
            heard = struct.unpack_from("<I", whole, STATION_BUS)[0] != NO_BUS or station == current
            decks = min(struct.unpack_from("<I", whole, STATION_DECK_COUNT)[0], DECKS_MAX)
            for deck in struct.unpack_from(f"<{DECKS_MAX}Q", whole, STATION_DECKS)[:decks]:
                start = self.memory.read(deck, DECK_VOLUME + 4) if deck else None
                if start and start[:8] == music:
                    found.append((deck, heard, struct.unpack_from("<f", start, DECK_VOLUME)[0]))
        return found

    def is_deck(self, deck):
        return self.number(deck, "<Q") == self.base + DECK_VTABLE

    def set(self, deck, level, now=None):
        """Brings one deck (at volume `now`, read here if not given) to the level. True when it had to be written."""
        if now is None:
            now = self.number(deck + DECK_VOLUME, "<f")
        if now is None or math.isnan(now) or not SILENT * 2 <= now <= LOUDEST:
            self.held.pop(deck, None)
            return False
        kept = self.held.get(deck)
        game = kept[0] if kept and kept[1] == now else now    # another value than ours: the game wrote it
        want = wanted(game, level)
        if self.dry:   # nothing is written, so nothing is held: count each planned change once
            planned = want != now and self.planned.get(deck) != (now, want)
            self.planned[deck] = (now, want)
            self.writes += planned
            return planned
        if want == game:
            self.held.pop(deck, None)
        else:
            self.held[deck] = (game, want)
        if want == now or not self.is_deck(deck):
            return False
        self.writes += 1
        return self.memory.write(deck + DECK_VOLUME, struct.pack("<f", want))

    def adopt(self, level):
        """After a helper that ended without putting the decks back: a deck at exactly that level was the game's 0."""
        ours = wanted(0.0, level)
        for deck, _, volume in self.decks() or []:
            if level != 0 and volume == ours:
                self.held[deck] = (0.0, ours)

    def all(self, level):
        """Every deck. False while the game has no radio."""
        decks = self.decks()
        if decks is None:
            return False
        seen = set()
        for deck, _, volume in decks:
            seen.add(deck)
            self.set(deck, level, volume)
        self.held = {deck: kept for deck, kept in self.held.items() if deck in seen}
        self.hot = [deck for deck, heard, _ in decks if heard]
        return True

    def heard(self, level):
        """Only the decks heard now: cheap enough for every few milliseconds."""
        for deck in self.hot:
            self.set(deck, level)

    def idle(self, level):
        return level == 0 and not self.held


class Keys:
    """Turns key states into presses, with repeats while a key is held."""

    def __init__(self):
        self.since, self.fired = {}, {}

    def pressed(self, key, down, now):
        if not down:
            self.since.pop(key, None)
            return False
        if key not in self.since:
            self.since[key], self.fired[key] = now, now
            return True
        if now - self.since[key] >= HOLD_FIRST and now - self.fired[key] >= HOLD_NEXT:
            self.fired[key] = now
            return True
        return False


class Level:
    """The chosen level and the one to go back to from off; kept in a file between starts."""

    def __init__(self, path):
        self.path, self.level, self.before, self.clean = path, 0.0, -12.0, True
        self.fixed = False   # a dry run or a level given for a check: the file is not changed
        try:
            with open(path, encoding="utf-8") as file:
                saved = json.load(file)
            self.level = self.valid(saved.get("level"), 0.0)
            self.before = self.valid(saved.get("before"), -12.0)
            self.clean = saved.get("clean") is True
        except (OSError, ValueError, AttributeError):
            pass

    @staticmethod
    def valid(value, otherwise):
        good = isinstance(value, (int, float)) and not isinstance(value, bool) and SILENT <= value <= 0
        return float(value) if good else otherwise

    def key(self, key):
        """Applies a key. True when the level changed."""
        old = self.level
        if key == KEY_OFF:
            if self.level > SILENT:
                self.before, self.level = self.level, SILENT
            else:
                self.level = self.before if self.before > SILENT else -12.0
        else:
            self.level = stepped(self.level, 1 if key == KEY_QUIETER else -1)
        return self.level != old

    def save(self, clean):
        if self.fixed:
            return
        text = json.dumps({"level": self.level, "before": self.before, "clean": clean})
        try:
            with open(self.path + ".tmp", "w", encoding="utf-8") as file:
                file.write(text)
            os.replace(self.path + ".tmp", self.path)
        except OSError:
            pass


# ---- Windows ---------------------------------------------------------------------------------------------------

def windows():
    from ctypes import wintypes as w

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)

    class Entry(ctypes.Structure):
        _fields_ = [("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t),
                    ("module", w.DWORD), ("threads", w.DWORD), ("parent", w.DWORD), ("priority", w.LONG),
                    ("flags", w.DWORD), ("name", w.WCHAR * 260)]

    k32.OpenProcess.restype = w.HANDLE
    k32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    k32.CloseHandle.argtypes = [w.HANDLE]
    k32.ReadProcessMemory.argtypes = [w.HANDLE, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t,
                                      ctypes.POINTER(ctypes.c_size_t)]
    k32.WriteProcessMemory.argtypes = k32.ReadProcessMemory.argtypes
    k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    k32.CreateToolhelp32Snapshot.restype = w.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [w.DWORD, w.DWORD]
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [w.HANDLE, ctypes.POINTER(Entry)]
    k32.GetCurrentProcess.restype = w.HANDLE
    k32.SetPriorityClass.argtypes = [w.HANDLE, w.DWORD]
    k32.CreateMutexW.restype = w.HANDLE
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, w.BOOL, w.LPCWSTR]
    psapi.EnumProcessModulesEx.argtypes = [w.HANDLE, ctypes.POINTER(ctypes.c_uint64), w.DWORD,
                                           ctypes.POINTER(w.DWORD), w.DWORD]
    u32.GetForegroundWindow.restype = w.HWND
    u32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    u32.GetAsyncKeyState.restype = ctypes.c_short

    class Game:
        def __init__(self, pid, write):
            rights = 0x0400 | 0x0010 | 0x100000 | (0x0020 | 0x0008 if write else 0)   # query, read, wait; write
            self.pid, self.handle = pid, k32.OpenProcess(rights, False, pid)
            self.buffers, self.done = {}, ctypes.byref(ctypes.c_size_t())

        def read(self, at, size):
            data = self.buffers.get(size)
            if data is None:
                data = self.buffers[size] = ctypes.create_string_buffer(size)
            good = k32.ReadProcessMemory(self.handle, at, data, size, self.done) and self.done._obj.value == size
            return data.raw if good else None

        def write(self, at, data):
            done = ctypes.c_size_t()
            return bool(k32.WriteProcessMemory(self.handle, at, data, len(data), ctypes.byref(done))) and done.value == len(data)

        def running(self):
            return k32.WaitForSingleObject(self.handle, 0) == 0x102   # WAIT_TIMEOUT: not ended

        def image(self):
            """Where the game's image with the known build stamp is loaded, or None."""
            modules, needed = (ctypes.c_uint64 * 2048)(), w.DWORD()
            if not psapi.EnumProcessModulesEx(self.handle, modules, ctypes.sizeof(modules), ctypes.byref(needed), 3):
                return None
            for base in modules[:min(needed.value // 8, 2048)]:
                head = self.read(base, 0x400)
                if not head or head[:2] != b"MZ":
                    continue
                pe = struct.unpack_from("<I", head, 0x3C)[0]
                if pe <= 0x3F0 and head[pe:pe + 4] == b"PE\0\0" and struct.unpack_from("<I", head, pe + 8)[0] == BUILD:
                    return base
            return None

        def close(self):
            k32.CloseHandle(self.handle)

    def processes():
        found, entry = {}, Entry()
        entry.size = ctypes.sizeof(Entry)
        snapshot = k32.CreateToolhelp32Snapshot(2, 0)
        more = k32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            found.setdefault(entry.name.lower(), entry.pid)
            more = k32.Process32NextW(snapshot, ctypes.byref(entry))
        k32.CloseHandle(snapshot)
        return found

    def in_front(pid):
        owner = w.DWORD()
        u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), ctypes.byref(owner))
        return owner.value == pid

    def down(key):
        return u32.GetAsyncKeyState(key) & 0x8000 != 0

    def only_one():
        handle = k32.CreateMutexW(None, False, "Local\\GTA6RadioVolumeKeys")
        return handle and ctypes.get_last_error() != 183   # ERROR_ALREADY_EXISTS

    def low_priority():
        k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)   # below normal: the game goes first

    return Game, processes, in_front, down, only_one, low_priority


def main(arguments):
    dry, status = "--dry-run" in arguments, "--status" in arguments
    stay = "--stay" in arguments and not dry and not status   # never end by itself: wait for the next game start
    here = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(os.path.join(here, "data"), exist_ok=True)
    log_path = os.path.join(here, "data", "radiovol.log")

    def log(text):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + text
        try:
            with open(log_path, "a", encoding="utf-8") as file:
                file.write(line + "\n")
        except OSError:
            pass
        if sys.stdout:
            print(line, flush=True)

    Game, processes, in_front, down, only_one, low_priority = windows()
    low_priority()
    stop_path = os.path.join(here, "data", "stop")
    if "--stop" in arguments:
        with open(stop_path, "w", encoding="utf-8"):
            pass
        for _ in range(50):   # the helper looks for the file once a second and removes it
            time.sleep(0.2)
            if not os.path.exists(stop_path):
                print("the helper put the radio back and ended")
                return 0
        os.remove(stop_path)
        print("no helper was running")
        return 0
    if not status and not dry and not only_one():
        log("already running: this one ends")
        return 0
    if not status and not dry and os.path.exists(stop_path):
        os.remove(stop_path)   # left from a stop that found no helper
    level = Level(os.path.join(here, "data", "level.json"))
    level.fixed = dry or "--level" in arguments
    if "--level" in arguments:   # for a check without keys
        level.level = Level.valid(float(arguments[arguments.index("--level") + 1]), 0.0)
    seconds = float(arguments[arguments.index("--seconds") + 1]) if "--seconds" in arguments else None
    started = time.monotonic()
    log(f"started{' (dry run: nothing is written)' if dry else ''}{' (stays until stopped)' if stay else ''}; "
        f"level {level_text(level.level)}")
    skipped = None   # a game process the helper cannot use: left alone until it is gone

    seen = started
    while True:   # one round per game start
        running = processes()
        pid = running.get("vodka.exe")
        if not status and not dry and os.path.exists(stop_path):
            os.remove(stop_path)
            log("asked to stop: ended")
            return 0
        if pid or "vodka-launcher.exe" in running:
            seen = time.monotonic()
        if not pid or pid == skipped:   # before the game, or between two game starts
            if not pid:
                skipped = None
            if seconds and time.monotonic() - started > seconds:
                return 0
            if not stay and (status or time.monotonic() - seen > WAIT_FOR_GAME):
                log("no game and no launcher running: ended")
                return 0
            time.sleep(3 if stay else 2)
            continue
        game = Game(pid, write=not dry and not status)
        if not game.handle:
            if stay:
                log(f"cannot open the game (process {pid}): waiting for the next game start. "
                    "Is VODKA running as administrator?")
                skipped = pid
                continue
            log(f"cannot open the game (process {pid}): ended. Is VODKA running as administrator?")
            return 1
        base = None
        while base is None and game.running():   # the image is there a moment after the process
            base = game.image()
            if base is None:
                time.sleep(2)
        radio = Radio(game, base, dry) if base else None
        if radio and not radio.known_game():
            if stay:
                log("this is not the game build the helper knows (1.0.2.1): nothing is changed, "
                    "waiting for the next game start")
                game.close()
                skipped = pid
                continue
            log("this is not the game build the helper knows (1.0.2.1): nothing is changed, ended")
            return 1
        if radio:
            log(f"game found (process {pid})")
            if status:
                decks = radio.decks()
                if decks is None:
                    log("the game has no radio yet")
                    return 0
                volumes = [volume for _, heard, volume in decks if heard]
                log(f"{len(decks)} music decks, {len(volumes)} of stations heard now, at {volumes} dB")
                return 0
            if not level.clean:
                radio.adopt(level.level)
            level.save(clean=radio.idle(level.level))
            asked = run(radio, game, level, pid, in_front, down, log, seconds and started + seconds,
                        None if dry else stop_path)
            if asked:
                os.remove(stop_path)
                return 0
        game.close()
        if seconds and time.monotonic() - started > seconds:
            return 0
        log("the game ended")
        time.sleep(5)


def run(radio, game, level, pid, in_front, down, log, until, stop_path):
    """Until the game ends (None), the time is up, or the stop file appears (True)."""
    keys, full, alive, ready = Keys(), 0.0, 0.0, False
    try:
        while True:
            now = time.monotonic()
            if until and now > until:
                break
            if now - alive >= 1:
                alive = now
                if not game.running():
                    return None   # nothing left to put back
                if stop_path and os.path.exists(stop_path):
                    return True
            front = in_front(pid)
            for key in (KEY_QUIETER, KEY_LOUDER, KEY_OFF):
                if keys.pressed(key, front and down(key), now) and level.key(key):
                    level.save(clean=False)
                    log(f"radio: {level_text(level.level)}")
                    full = 0.0
            if radio.idle(level.level) and ready:
                time.sleep(0.02)   # at the game's own level: only the keys are watched
                continue
            if now - full >= FULL_EVERY:
                full, ready = now, radio.all(level.level)
                if radio.idle(level.level) and ready:
                    level.save(clean=True)
            else:
                radio.heard(level.level)
            time.sleep(FAST_EVERY)
    finally:
        if game.running() and radio.all(0.0):   # put every deck back
            level.save(clean=True)
        log(f"stopped; {radio.writes} volume changes {'planned (dry run: none written)' if radio.dry else 'written'}; "
            f"{time.process_time():.1f} s of processor time used")


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(0)
