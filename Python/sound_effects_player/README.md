# Sound Effects Player

A Windows/macOS/Linux system tray app that shows a scrollable list of
`.mp3`/`.wav` sound-effect files (from `C:\sound-effects` by default) on
a physical **Crystalfontz CFA039xx-N-VDNT** display, and plays them
through the PC's normal audio output - controlled entirely from the
module's own keypad.

Uses the same CFA039xx-N-VDxT protocol driver as the teleprompter and PC
Stats Monitor projects in this workspace.

CFA039xx-N-V covers both the CFA039A0-N-V and CFA039B0-N-V modules.

## Using it from the physical module

- **Up / Down** - scroll through the file list.
- **Checkmark (tick)** - play the highlighted file.
- **X (cross)** - stop whatever's currently playing.

The currently-playing file is shown in green even if you scroll the
cursor to a different row afterward - it keeps playing in the
background until it finishes naturally or you press X.

## Setup

```bash
pip install -r requirements.txt
python tray_app.py
```

**Python 3.14 note:** `requirements.txt` installs `pygame-ce` rather than
plain `pygame`. As of this writing, upstream `pygame` has no prebuilt
Windows wheel yet for Python 3.14 (it's a very new Python release), so
`pip install pygame` on 3.14 tries to compile it from source and fails
with a `distutils.msvccompiler` / `ModuleNotFoundError` error - even with
Visual C++ Build Tools installed, since pygame's build scripts rely on
`distutils` APIs that newer Python/setuptools removed. `pygame-ce` is a
community-maintained fork that's a full drop-in replacement (same
`import pygame` in the code, no source changes needed) and does ship a
prebuilt Windows wheel for 3.14, so it installs instantly with no
compiler needed. If you're on Python 3.12 or 3.13, plain `pygame` would
have worked fine too, but `pygame-ce` works everywhere `pygame` does, so
there's no downside to standardizing on it here.

It starts minimized to the system tray - no window pops up. If a
CFA039xx-N-VDNT happens to be plugged in over USB when the app starts,
it connects automatically in the background. If it's plugged in later,
click the tray icon (or right-click -> **Show Sound Effects**) and use
the **Physical Display** section: pick the port (or leave it on
**Auto-detect**) and click **Connect**.

**If Connect doesn't work:** every connect attempt is logged to
`sound_effects_player.log`, created next to `tray_app.py` the first
time the app runs. It records exactly what was tried and why it failed
(or succeeded) - open it after a failed Connect click for the real
underlying error, even if nothing appeared on screen.

## The sound-effects folder

Defaults to `C:\sound-effects`. Change it in the **Sound effects
folder** section (type a path or use **Browse…**), then click
**Refresh list** - or just drop new files into the existing folder and
click **Refresh list** to pick them up (the list isn't watched live).
Only `.mp3` and `.wav` files directly inside that folder are shown
(subfolders aren't scanned); if the folder doesn't exist yet or has no
matching files, the module shows "No .mp3/.wav files found" instead of
an empty screen.

## Using it from the PC itself

The same list, Play, and Stop controls are mirrored in the app's own
window - click the tray icon to open it. Click a file to select it,
double-click (or select + **▶ Play**) to play it, **■ Stop** to stop it.
This works identically whether or not a module is connected, so the app
is fully usable without the physical display too.

## Routing sound effects into a voice call (Discord/Zoom/Teams/etc.)

By default, sound effects play through Windows' normal default output
device - the same speakers/headphones as everything else, which only
you can hear. The **Audio output** section lets you send them somewhere
else instead: pick a device from the **Play through:** dropdown and
every sound effect from then on plays there. This is picked once and
remembered (saved to `sound_effects_player_settings.json` next to this
app) - not something to re-pick every time.

To make sound effects *audible to other people on a call*, without
having to switch your microphone in Discord/Zoom/Teams every time you
want to use it, you need a virtual audio device that can mix your real
microphone with this app's output into one feed. **VB-Audio Voicemeeter**
(free) is a solid option for this:

1. In Voicemeeter, plug your physical microphone into one of its
   hardware inputs, same as normal.
2. Set this app's **Play through:** dropdown to **VoiceMeeter Input**
   (one of Voicemeeter's virtual devices - it'll show up in the list
   automatically once Voicemeeter is running).
3. In Voicemeeter itself, route that virtual input's fader to the same
   output bus your microphone is going to (typically **B1**), and set
   Discord/Zoom/Teams's microphone/input to **Voicemeeter Output** -
   just once, not something you switch back and forth.
4. If you also want to *hear* the sound effects yourself while this is
   set up (rather than only the other people on the call), also route
   that same virtual input to Voicemeeter's **A1** (your physical
   headphones/speakers) - this is a separate routing toggle from step 3
   inside Voicemeeter, on the same input strip.

Once that's set up, the whole flow is: press a sound effect's Play
button (from the app window, or the physical module's checkmark key) and
it's heard by everyone on the call, with nothing to toggle each time.

If the device you picked here stops being available (e.g. Voicemeeter
isn't running), the app shows an error when it tries to play through it
rather than silently failing, and keeps using whichever device last
worked so playback doesn't break entirely.

## How it works

- **Playback** (`sound_player.py`) uses `pygame.mixer.music`, which
  supports both `.mp3` and `.wav` out of the box and streams the file
  rather than loading it fully into memory. Starting a new file while
  one's already playing just takes over cleanly - exactly how the
  checkmark button should behave.
- **Output device selection** (`sound_player.py`, `list_output_devices()`
  and `SoundPlayer.set_output_device()`) uses `pygame.mixer.init(devicename=...)`
  and `pygame._sdl2.audio.get_audio_device_names()` to target a specific
  playback device instead of the system default. This requires an
  SDL2-backed pygame build with that submodule - confirmed present in
  **pygame-ce 2.5.8** (this project's pinned minimum, `pygame-ce>=2.5`
  in `requirements.txt`); `list_output_devices()` degrades to an empty
  list gracefully on any build without it, rather than raising.
- **The on-device list** (`device_list.py`) uses the module's TrueType
  text objects, one per visible row (5 rows fit the 480x128 screen).
  Scrolling within the same "page" of 5 only updates the 1-2 rows that
  actually changed color/prefix; moving to a different page redraws the
  whole page. Filenames too long for the screen are truncated with an
  ellipsis, measured once against the module's own font metrics when
  the folder is scanned (not on every scroll, to avoid needless
  round-trips to the module).
- **Keypad input** (`tray_app.py`) polls the driver's keypad report
  queue every 50ms and dispatches up/down/tick/cross to the same
  selection/play/stop logic the PC-side buttons use - so the module and
  the on-screen Listbox always stay in sync no matter which one you use.

## Files

| File | Purpose |
|---|---|
| `sound_files.py` | Scans a folder for `.mp3`/`.wav` files. No GUI/device/audio dependency - reusable on its own. |
| `sound_player.py` | Thin wrapper around `pygame.mixer.music` for playing one file at a time, with output-device selection (e.g. a Voicemeeter/VB-Cable virtual device) for routing into a voice call. |
| `device_list.py` | Builds and updates the scrollable file-list text objects on the physical module. |
| `icon.py` | Generates the tray icon (a speaker glyph, green while playing). |
| `cfa039xx.py` | The CFA039xx-N-VDxT packet-protocol driver, shared with the teleprompter and PC Stats Monitor projects. |
| `tray_app.py` | The app itself: tray icon + menu + Tkinter window + physical-display connect controls + keypad polling. **Run this one.** |
| `sound_effects_player.log` | Created automatically next to `tray_app.py` on first run - a detailed log of every connect attempt, useful for diagnosing a Connect failure. Not included in the zip; appears once you run the app. |
| `sound_effects_player_settings.json` | Created automatically next to `tray_app.py` the first time you pick a non-default audio output device - remembers that choice across runs. Not included in the zip. |
| `tests/mock_device.py` | A protocol-accurate software simulator of the CFA039xx, for testing without real hardware. |
| `tests/test_sound_files.py` | Folder-scanning unit tests. |
| `tests/test_sound_player.py` | Playback unit tests (real pygame mixer, SDL's "dummy" audio driver - no sound card needed to run these). |
| `tests/test_device_list.py` | Drives the real `DeviceList` + driver against the simulator: page windowing, selected/playing colors, truncation. |
| `tests/test_app_headless.py` | Drives the real app (real Tkinter, real tray icon) under Xvfb - folder scan, listbox, Play/Stop. |
| `tests/test_keypad_navigation.py` | End-to-end: simulates real up/down/tick/cross button presses against the mock device. |
| `tests/test_connect_result_race.py` | Regression test for the connect-race bug fixed on 2026-08-17 - see below. |
| `tests/test_empty_text_object_fix.py` | Regression test for the real root cause of the Connect failure - see "Real root cause found" below. |
| `tests/test_write_retry.py` | Regression test for the write-timeout crash fix - see "A second real bug" below. |
| `tests/test_module_detection.py` | Checks that auto-detect accepts both the CFA039A0 and CFA039B0, and skips other modules. |

## Testing without a real desktop, module, or sound card

```bash
sudo apt install stalonetray socat ffmpeg   # or any lightweight X11 tray host

# virtual serial pair + simulator
socat -d -d pty,raw,echo=0,link=/tmp/ttyDEV pty,raw,echo=0,link=/tmp/ttyHOST &
python tests/mock_device.py /tmp/ttyDEV &

# virtual display + tray host
Xvfb :42 -screen 0 1024x768x24 &
DISPLAY=:42 stalonetray &

# SDL's dummy audio driver: playback still runs and times correctly
# (get_busy() reflects the real file duration), it just doesn't need an
# actual sound card.
export SDL_AUDIODRIVER=dummy

python tests/test_sound_files.py
python tests/test_sound_player.py
DISPLAY=:42 python tests/test_device_list.py
DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_app_headless.py
DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_keypad_navigation.py
DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_connect_result_race.py
python tests/test_write_retry.py   # no serial port/Xvfb needed
python tests/test_module_detection.py   # no serial port/Xvfb needed
```

### Python 3.14 pygame install fix (2026-08-17)

`requirements.txt` installs `pygame-ce` rather than plain `pygame` -
see the "Python 3.14 note" under Setup above for why.

### A connect bug found (and fixed) on real hardware (2026-08-17)

On a real machine, clicking **Connect** could show "Connecting…" for a
moment and then silently drop back to "Not connected" with no error
message at all - even though the module was plugged in, showed up
correctly in Device Manager, and other apps sharing this same driver
could connect to it fine.

The cause: this app's Connect button uses a background worker thread
per connect attempt (so the UI doesn't freeze while the port is probed)
plus a "generation counter" so a manual click always wins over the
silent auto-connect that runs at startup. The old implementation put
every attempt's result on one shared queue - but if more than one
attempt was ever in flight at once (e.g. a click during the startup
auto-probe, or two clicks close together), whichever attempt's polling
loop happened to run next would pull whatever was at the head of that
shared queue, even if it actually belonged to a *different* attempt.
That could hand a real manual-click failure to the auto-connect's
polling loop, which is deliberately silent (no popup) by design - so
the error got swallowed instead of shown.

Fixed by keying each attempt's result to its own generation number
instead of a shared queue, so one attempt's polling loop can never see
another attempt's result. `tests/test_connect_result_race.py` drives
this logic directly and confirms a manual failure always shows its
error popup, and a stale/superseded attempt's result never overwrites
a real connection.

This pattern was shared with PC Stats Monitor (both apps needed the
same "manual click beats a silent startup auto-connect" behavior), so
the identical fix was applied there too, with the same regression test.

If you still see "Not connected" with no error message on the physical
display after picking up this fix, that's a different problem -
Device Manager confirming the module's COM port, and closing any other
CFA039xx app that might already be holding that port open (Windows only
allows one process to have a COM port open at a time), are the next
things to check.

### The real root cause, found via connect logging (2026-08-17)

The fix above was a real bug, but it turned out not to be what was
actually causing the "Connecting… → Not connected, no message" symptom
on the real hardware that reported it. The connect logging added right
after that fix (see "If Connect doesn't work" under Setup above)
revealed the real story: the connection itself was succeeding every
time - the crash was happening one step later, while building the
on-device file list, with the module returning `command 0x2B error 3:
Invalid command length / options`.

The cause: `device_list.py` creates each list row's text object with an
empty string initially (`d.new_text_object(obj_id, MARGIN_X, y, "")`),
meaning zero text bytes on the wire. Real hardware rejects that outright
- the software simulator used during development didn't enforce this,
so it went unnoticed until real hardware was tested. Fixed in
`cfa039xx.py`'s `new_text_object()`/`modify_text_object()` by
substituting a single space for an empty string before it's ever put on
the wire (a lone space renders as effectively blank, so nothing visibly
changes). `tests/test_empty_text_object_fix.py` confirms this directly,
and the mock device was updated to enforce the same rejection real
hardware does, so this class of bug will be caught by testing going
forward instead of only showing up on real hardware.

A second real bug compounded this one and is why no error message ever
appeared even though the code did try to show one: `_handle_device_error()`
set the status text to `"Display error: ..."` and then immediately
called the disconnect cleanup, which unconditionally overwrote that
same status var back to `"Not connected"` a moment later - both
happening synchronously before the window ever repainted, so the real
message was never actually visible. Fixed by having the disconnect
cleanup accept the final status text as a parameter instead of always
hard-coding "Not connected", and a popup was added for this class of
error too (previously it only ever showed as status text). This same
pair of bugs was fixed identically in PC Stats Monitor, which shares
this code.

### A second real bug found once Connect got further: low-level write failures (2026-08-17)

With the empty-text-object fix above, Connect got past the point it used
to crash at - and on real hardware, immediately hit a *different*
uncaught crash while building the on-device list. This showed up in two
separate real-hardware reports, in two different flavors of the same
underlying problem:

```
serial.serialutil.SerialTimeoutException: Write timeout
```

and, on a later run:

```
serial.serialutil.SerialException: WriteFile failed (PermissionError(13, 'The device does not recognize the command.', None, 22))
```

Both come straight out of a plain `self._ser.write(...)` call inside
`send_command()`. Both are known pyserial/Windows quirks with USB-CDC
virtual COM ports - not necessarily a sign the connection is actually
dead - and `SerialTimeoutException` is actually a subclass of the
broader `SerialException`, so they're really the same class of problem
surfacing two different ways. The real bug was that nothing caught
either of these anywhere in the app, so they escaped past every
`except (CFA039xxError, CFA039xxTimeout)` and crashed as an unhandled
Tkinter callback exception instead of being shown as a normal device
error - which also explains why the status bar was seen stuck on
"Connecting…": the code that would have reset it never got to run.

Fixed inside the driver itself (so every app using it benefits, not just
this one): `cfa039xx.py` now retries a stuck write a couple of times on
any `serial.SerialException` before giving up, and converts a persistent
failure into the same `CFA039xxTimeout` every caller already knows how
to handle - it can no longer escape uncaught, regardless of which of the
two flavors above it is. `tests/test_write_retry.py` drives this
directly with a fake serial stub (no real/simulated port needed) and
confirms, for *both* exception flavors: a transient failure that clears
up within a couple of retries is invisible to the caller, and one that
never clears up comes out as `CFA039xxTimeout`, never a raw pyserial
exception.

**Note:** the "WriteFile failed" traceback above was captured from a
build that still had the *first*, narrower version of this fix (which
only caught `SerialTimeoutException`, not the broader
`SerialException`) - so if you see a raw `serial.serialutil.*` traceback
again after this delivery, please double-check you're running from a
freshly extracted copy of the latest zip, not an older unzipped folder
left over from an earlier attempt.

### The retry itself needed to be less trigger-happy (2026-08-17)

With the broadened fix above, the app correctly caught the write
failure and showed a clean error instead of crashing - real progress.
But on the next real-hardware run, all 3 immediate, back-to-back
retries failed the exact same way ("Write failure sending command 0x2B
after 3 attempts... last error: Write timeout"), meaning an instant
retry with no gap wasn't enough - whatever is stalling the write needs
a moment, not just another attempt right away.

Bumped `_write_with_retry()` to 5 attempts with a short delay (150ms)
between each, and added a best-effort `reset_output_buffer()` call
before each retry in case a stuck OS-level output buffer is part of
what's blocking the next write (wrapped so a port that doesn't support
it can't break the retry itself). `tests/test_write_retry.py` was
extended to confirm the buffer-reset is actually attempted between
retries and that a broken/missing `reset_output_buffer()` doesn't
prevent a subsequent write from succeeding.

If write failures persist even after this, it's worth treating as a
possible hardware/USB-level issue rather than something more retries
can paper over - things worth trying on the hardware side: a different
(short, known-good) USB cable, a different USB port (ideally directly
on the motherboard rather than through a hub or a keyboard/monitor's
built-in hub), and checking Device Manager for any warning icon on the
module's COM port.

### The write really was persistent, not transient - patience bumped further (2026-08-17)

With the fix above, the app worked exactly right on the next real-hardware
run: no crash, a clean popup, and the app cleanly back at "Connect" -
both bug fixes confirmed working correctly. But the write itself still
failed every single one of the 5 delayed retries, identically each
time.

A pattern emerged across every round of this: the failure always
happens on the *very first* command 0x2B (TrueType Fonts) call after
connecting - never on any of the several other commands that already
succeeded earlier in the same connect sequence, and never on a command
0x2B call carrying an *empty* payload (which gets back a fast, normal
protocol error instead of a write failure - that's the earlier
empty-text-object bug, a completely different, already-fixed issue).
That pattern is consistent with the module needing real, but bounded,
time to prepare its font renderer/cache the first time it's actually
asked to draw real text - **unconfirmed**, but well-motivated by what's
been observed across three rounds of testing.

Bumped the retry budget from 5 attempts/150ms delay to **15 attempts
with a 300ms delay (up to ~4 seconds total)**, on the theory that a
one-time font-engine warm-up needs more patience than a quick USB
hiccup would. Also added logging of every write attempt (success or
failure, with elapsed time) inside `cfa039xx.py` itself, tagged to the
same log file, so if this still fails the next log capture will show
exactly how long it waited and how many attempts it made - real
evidence either way, instead of another guess.

### The real cause: a dead OS handle, not a warm-up delay (2026-08-17)

The 15-attempt build got tested and came back with a full log capture -
and it changed the diagnosis. Two things stood out:

First, why did PC Stats Monitor work perfectly on its very first build
while this app kept hitting write failures? Not because its code is more
careful - PC Stats Monitor never creates a single text object at all, it
draws CPU/RAM/disk as progress-bar widgets, a completely different
command. It was never going to hit a text-object bug because it never
uses text objects. The teleprompter, on the other hand, draws every
single word as a text object (command 0x2B) and is confirmed working on
real hardware - which actually rules out the "font renderer needs a
one-time warm-up" theory from the section above, since the teleprompter
would need that warm-up too and has never shown this symptom.

Second, the actual log told a much more specific story. `setup()`
(font size, background color, 5 placeholder text objects) all
acknowledged instantly, no retries needed. Then the very next write -
the first one carrying a real filename instead of a placeholder space -
blocked for exactly the configured 2-second write timeout before
failing, retried a few more times the same way, then flipped to failing
*instantly* with the "device does not recognize the command" error -
and from that point on, **every subsequent write, on every remaining
row, every color command, even the cleanup/disconnect commands that ran
afterward, failed the exact same way for the rest of the session**.
That's not a device that's slow to respond to text - that's a Windows
COM port handle that died partway through and never recovered on its
own. It also explained something ugly in the same log: the app's own
error-cleanup path (closing text objects, clearing the display) kept
retrying the full 15-attempt/~4-second gauntlet for *each* doomed
command it sent afterward, one after another - nearly a minute of a
frozen-looking app before the error dialog finally appeared.

Two fixes, both in `cfa039xx.py`:

1. **One reopen attempt right after the first failure.** Every real
   capture so far shows a write never recovering just by retrying into
   the same handle - so now, the first time a write fails,
   `_write_with_retry()` closes and reopens the same port once (a fresh
   OS-level handle) before continuing to retry, instead of only ever
   retrying into the handle that's already shown itself to be bad.
2. **Give up fast, everywhere, once it's clear.** Once every attempt
   (including the reopen) is exhausted, the connection is now marked
   disconnected immediately, before the error is raised - so every other
   command the app tries afterward (finishing the list, cleanup,
   disconnect) fails instantly instead of independently repeating the
   same multi-second dead end. What used to be a near-minute-long freeze
   should now be a single ~4-16 second wait for the first failure,
   then an immediate, clean error dialog.

`tests/test_write_retry.py` now also covers both: that a write failure
triggers exactly one reopen (verified with a fake stub swapped in when
the reopen "happens"), and that giving up marks the connection
disconnected so a following command fails fast via the existing
"Not connected" check rather than retrying again. Whether the reopen
itself actually recovers the link on Aaron's exact hardware is still
unconfirmed - if it doesn't, this at least turns an unusable ~minute-long
freeze into a quick, clear failure, which is a much easier thing to
diagnose further from (and to just try again from, since Connect itself
is cheap).

### It wasn't the hardware after all - the real trigger was a placeholder-to-full-text jump (2026-08-17)

Following the hardware-dropout evidence above, Aaron swapped USB ports
(no change) and then tested with Crystalfontz's own **cfTest** utility -
which drew real text on the exact same module, cable, and port without
any issue at all. That ruled hardware out. Something in this app's own
use of the driver was the actual trigger after all.

Going back through every failure across all six rounds, one thing had
been true every single time and hadn't been weighted heavily enough: the
failure was always the very *first* `modify_text_object()` call for a
given row - never a `new_text_object()` call, even for the exact same
row a moment earlier. `device_list.py`'s old `setup()` created every row
with a single-space placeholder (`new_text_object(..., " ")`), and the
first time `show()` ran, immediately turned around and called
`modify_text_object()` to replace that 1-character placeholder with the
real filename - a large, sudden jump in content length, via the *modify*
path specifically. The teleprompter, which calls `modify_text_object()`
constantly on this same driver, never does this: every word slot is
created with its real text directly and modified between similarly-sized
real words afterward - it never jumps from near-nothing to something
much longer through a modify call. That's consistent with everything
seen: cfTest working (it's not exercising this exact pattern), the
teleprompter never showing this symptom despite heavy `modify_text_object()`
use, and the failure always landing on that first modify specifically.

**Still a hypothesis, not confirmed** - but a well-motivated, testable
one, and cheap and safe to try regardless of whether it turns out to be
the whole story. Fixed in `device_list.py`: rows are no longer
pre-created with placeholder text in `setup()` at all. Instead,
`_set_row()` now tracks which row ids have actually been created yet,
and the first time a given row gets real content, it's created directly
via `new_text_object()` with that real text - only *later* changes to an
already-created row (scrolling, page shifts, selection/color changes)
go through `modify_text_object()`, exactly matching the pattern the
teleprompter has always used safely. `tests/test_device_list.py` was
updated to confirm the initial page render for a freshly-connected list
goes through `new_text_object()`, not `modify_text_object()`.

This is scoped entirely to `device_list.py` - not the shared
`cfa039xx.py` driver - since it's about how this app was using text
objects, not a bug in the protocol layer itself. The teleprompter and PC
Stats Monitor don't need this change: the teleprompter never did the
placeholder-then-modify pattern to begin with, and PC Stats Monitor
doesn't use TrueType text objects at all.

**Follow-up (2026-08-17):** confirmed on real hardware - the fix above
worked. Connect went through with zero write failures or crashes for
the first time in this whole saga; the physical module simply didn't
show anything, and the app was otherwise fully responsive. Two more
issues turned up from the resulting log, both fixed here:

1. **A new, different protocol error**: pressing Play, well after
   Connect, produced `command 0x28 error 32: Object ID number not in
   use` for a row that had already been created and colored
   successfully during Connect - and the log showed a low-level write
   failure on that same command immediately beforehand (the same
   pyserial/Windows write quirk `_write_with_retry()` already handles,
   recovered via the round-5 reopen). That combination points at the
   *module itself* having reset at that moment, wiping its onboard
   object table, rather than a bug in this app's own bookkeeping.
   `DeviceList._apply_rows()` now catches error 32 specifically,
   forgets everything it thought was already on the module, and rebuilds
   the current page from scratch once before giving up - so a mid-session
   module reset is recovered from automatically instead of showing an
   error and forcing a full disconnect. Also fixed a related ordering
   issue found via the same log: creating a text object and setting its
   color in the same uncommitted batch could itself trigger this same
   error 32, since the object apparently isn't visible to the style/color
   command family until a `flush_display()` commits it - rows are now
   created and flushed first, then colored, in two passes.
2. **The still-unexplained "nothing shows" symptom finally had a fully
   clean log to test against** - every command during Connect succeeded,
   with sensible width/height values reported back, and still nothing
   appeared physically. The one known, never-actually-tested difference
   from the teleprompter's (confirmed working) renderer was removed:
   `setup()` no longer calls `set_background_color()` at all, matching
   the teleprompter's approach of relying on the module's default black
   background. This was already very close to black anyway
   (`rgb_to_565(10, 10, 16)`), so no visible change expected if this
   wasn't the cause - but it was the only concrete lead left to test.

`tests/test_device_list.py` now also covers the error-32 recovery path
directly (a monkeypatched color call that raises error 32 once, then
confirms the row gets rebuilt rather than the call raising). Full
regression suite (8 tests) green.

### A third real-hardware bug: the color pass timing out right after the interim flush (2026-08-17)

The two fixes above were tried on real hardware and the error-32 issue
did not recur - but a **new** failure showed up in its place, at the
exact same spot in the code (the color pass, immediately following the
interim `flush_display()` for newly-created rows): `CFA039xxTimeout: No
response to command 0x28 within 1.5s` on the very first
`set_object_text_color()` call. This happened identically on two
separate connect attempts in the same log capture (the app auto-retries
after a failure), always right after the "interim flush_display() done"
line - a deterministic repeat like that, at the identical spot on a
completely fresh connection, pointed at a timing issue rather than
random flakiness.

The flush's own OK response came back fine (otherwise that log line
would never have printed), so the module wasn't failing to respond in
general. The likely explanation: the module keeps actually redrawing the
screen for a short while *after* it sends that OK for the flush, and a
command that lands during that window doesn't get serviced in time -
worse the more rows were just created, since that's more drawing work.

Two mitigations, both scoped to `device_list.py` and both sized to how
many rows were actually just created:

1. A short settle delay (`0.15s` per newly-created row, capped at `1s`)
   right after the interim flush, before the color pass starts.
2. If the first post-flush color-set for a freshly-created row still
   times out, `device_list.py` now waits half a second and retries that
   one call once with a longer response timeout (3s instead of the usual
   1.5s) before giving up for real. `flush_display()` itself also now
   waits up to 4s for its own OK, instead of 1.5s, in case a bigger batch
   ever makes the flush's own acknowledgement (not just the drawing after
   it) slower to arrive.

`tests/test_device_list.py` covers this directly too (a monkeypatched
color call that times out once on a just-created row, then confirms the
retry succeeds with the longer timeout instead of the call raising).
Full regression suite (8 tests) green.

### Round 10: it wasn't a slow response after all - the module was actually resetting (2026-08-17)

The settle delay + retry from the previous round were tried on real
hardware and weren't enough - the exact same timeout still happened, in
the exact same spot. But this time Aaron reported something new and
very telling: **the physical screen visibly flashed black** right
around when the error happened, and the log showed the underlying
serial write itself then started failing, followed by the same "a
device which does not exist was specified" error from round 6 when the
driver tried to reopen the port. A black flash plus the module
disappearing from Windows' device list isn't a slow response - it's the
module actually resetting. No timeout, however long, can wait out a
device that's rebooting.

The working theory now: pushing several newly-created objects to the
screen in one single flush is enough of a spike - in current draw
and/or on-device processing - to brown out or otherwise crash a module
that's already running close to its margins (consistent with round 6's
marginal-power/cable evidence). Crystalfontz's cfTest, which never
creates 5 objects and commits them all in one shot, would never trigger
this even on the same borderline hardware - which is why it worked fine
there.

The fix: instead of creating all 5 rows and flushing once at the end,
`device_list.py` now flushes **each newly-created row individually**,
with a short pause afterward, before moving on to the next one. This
turns one big five-object commit into five much smaller ones, spreading
out whatever load was causing the spike instead of asking the module to
redraw everything at once. The color pass still batches normally (this
issue has only ever shown up around *creating* several objects at once,
never around just recoloring them), but every color-set call keeps a
retry-with-a-longer-timeout safety net regardless, and a timeout
anywhere in the sequence - not just error 32 - now triggers the same
"forget everything and rebuild the page from scratch once" recovery
already in place for a mid-session object-table reset.

`tests/test_device_list.py` now also confirms creating 3 new rows
produces 4 `flush_display()` calls (one per row plus the final one for
colors), not a single shared flush for the whole batch. Full regression
suite (9 tests) green. **Not yet re-tested against real hardware** -
this is the next thing to verify. If the module still resets even with
individual per-row flushes, that would point even more strongly at a
hardware power/cable margin issue that no amount of software pacing can
fully paper over, and trying a powered USB hub or a different power
source for the module would be the next thing worth trying.

### Round 11: content finally appeared on the screen! And the next wall was one command too many at once (2026-08-17)

Round 10's individual per-row flush was tried on real hardware and it
worked - **the list actually rendered on the physical screen for the
first time in this entire saga.** The long-running "connects cleanly,
nothing shows on the module" mystery is resolved: the combination of
round 7 (no more placeholder-to-full-text jumps), round 8 (no more
same-batch create+color ordering issue), and round 10 (no more batched
multi-object flush) together were what it took.

It then hit one more wall, again identically on two separate fresh
connections: with 3 real files (so 2 of the 5 visible rows were always
going to be blank filler), the first 4 rows' individual create+flush
cycles succeeded cleanly - and the 5th, last one, timed out the same
way rounds 9-10 did, again followed by the module briefly vanishing
from Windows' device list.

That's a real change in the picture: individual per-row flushing does
work (four of them went through fine, with visible on-screen results to
prove it) - it just doesn't fully eliminate the risk, and a burst of
enough of them back-to-back can still eventually trip something. Rather
than guess at a "safe" burst size, the actual fix is to not send
commands that don't need to be sent at all: **every page build used to
always create a full `VISIBLE_ROWS` (5) worth of objects, padding out
unused rows with a blank placeholder, regardless of how many files
there actually were.** With only 3 files, 2 of those 5 objects were
always blank filler. `device_list.py` no longer creates a row unless
there's an actual file for it, and if the file list shrinks and a row
that used to have content no longer does, that row is now removed from
the module (`remove_object()`) instead of being sent an empty string.
For today's exact scenario (3 files), this cuts the initial burst from
5 create+flush cycles down to 3 - avoiding the wall entirely rather
than needing to survive it.

For a longer file list where a full page of 5 real files is genuinely
needed, this doesn't change anything - if the same wall shows up there,
that would be the next real signal that either the per-row settle delay
still needs to be longer, or this is fundamentally a hardware power/
cable margin that only a powered hub or different power source can
fully resolve.

`tests/test_device_list.py` now covers both directly: only the rows
that actually have a file get created (not padded out to a full page),
and shrinking the file list removes the rows that no longer have one.
Full regression suite (8 tests) green.

**Confirmed on real hardware**: round 11 fixed Aaron's exact (3-file)
test - the list rendered on the physical screen with no crash. The only
remaining issue was cosmetic: the first row was rendering high enough
to get visually clipped at the top edge of the screen. Fixed by bumping
`MARGIN_TOP` from `6` to `11` in `device_list.py` - every row's y-offset
is computed from this same constant, so this shifts the whole list down
5px uniformly instead of special-casing the first row.

### A real latency bug found (and fixed) while building this

While writing the keypad-navigation test with tight timing assertions,
every command/keypress round trip turned out to take ~200ms - way more
than expected for a local serial link. The cause: `cfa039xx.py`'s
background reader thread called `self._ser.read(256)`, and pyserial's
`read(n)` blocks until either `n` bytes arrive *or the read timeout
expires* - it doesn't return early just because a (much smaller) packet
already arrived. Since our packets are almost always well under 256
bytes, every single response paid close to the full ~0.2s read timeout
before being handed back. Fixed by reading 1 byte first (which only
blocks when the link is genuinely idle) and then draining whatever else
is already buffered (`in_waiting`, which never blocks) - round-trip
latency dropped from ~200ms to well under 1ms in testing.

This bug lived in the shared driver, so it affected the teleprompter and
PC Stats Monitor apps too (slower-than-necessary keypress/update
response on real hardware) - it's been fixed in all three projects'
`cfa039xx.py`, along with the equivalent fix in each project's
`tests/mock_device.py` (which had the same read-size issue on its own
side, only affecting simulated test speed, not real hardware).
