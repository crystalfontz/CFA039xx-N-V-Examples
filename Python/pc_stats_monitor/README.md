# PC Stats Monitor

A lightweight system tray app that shows live PC stats: total RAM, used
RAM, RAM %, overall + per-core CPU %, and % used for every fixed disk -
and can now also mirror CPU / RAM / primary disk usage onto a physical
**Crystalfontz CFA039xx-N-VDNT** display, using the same protocol driver
as the CFA039xx teleprompter project.

CFA039xx-N-V covers both the CFA039A0-N-V and CFA039B0-N-V modules.

GPU is left out of the PC-side stats for now (you can ask to have it
added - see "Adding GPU support" below).

## Setup

```bash
pip install -r requirements.txt
python tray_app.py
```

Works on Windows, macOS, and Linux (via `psutil` + `pystray`), though it
was built with Windows as the primary target - see the macOS note in
`tray_app.py`'s docstring if you run it there.

## Using it

- It starts minimized to the system tray - no window pops up.
- The tray icon itself is a ring that fills up with your CPU load,
  colored green (< 50%), yellow (50-80%), or red (> 80%), so you can see
  load at a glance without opening anything.
- Hover the tray icon for a one-line tooltip: `CPU 23% | RAM 61% | Disk 47%`.
- Click the tray icon (or right-click → **Show Stats**) to open the
  details window: overall + per-core CPU, RAM used/total, every fixed
  drive's usage, and the physical-display connection controls.
- Closing that window (the X button) just hides it back to the tray -
  use the tray menu's **Quit** to actually exit.
- Right-click → **Refresh now** forces an immediate update if you don't
  want to wait for the next automatic tick (every 1.5 seconds).

## Showing stats on the physical CFA039xx-N-VDNT

If a CFA039xx-N-VDNT happens to be plugged in over USB when the app
starts, it connects to it automatically in the background - no action
needed. If it's plugged in later, open **Show Stats** and use the
**Physical Display** section at the top: pick the port (or leave it on
**Auto-detect**) and click **Connect**.

**If Connect doesn't work:** every connect attempt is logged to
`pc_stats_monitor.log`, created next to `tray_app.py` the first time
the app runs. It records exactly what was tried and why it failed (or
succeeded) - open it after a failed Connect click for the real
underlying error, even if nothing appeared on screen.

Once connected, the module shows three live bars - CPU, RAM, and your
primary disk - each colored green/yellow/red by the same thresholds as
the tray icon, using the module's own built-in progress-bar graphics
objects (so the "NN%" text is drawn by the module itself, not by us).
Click the same button again (now labeled **Disconnect**) to release the
port.

The module's 6-key keypad also lights up to match whichever stat is
"on deck": it cycles **CPU → RAM → Disk**, in that fixed order, each one
showing its own green/yellow/red threshold color. Rather than snapping
all six keys to the new color at once, each phase **rolls the color
across the keys one at a time** - left, up, right, down, tick, then
cross - like a chase/wipe effect, holds fully lit for a moment, then the
next phase rolls its own color across in the same order. After all
three phases have shown, it pauses 10 seconds before the next cycle
starts back at CPU. For example: CPU at 30% rolls green across the
keys, then RAM at 80% rolls red across them the same way, then Disk at
73% rolls yellow, then a 10-second pause, then it repeats. Check
**Pause keypad color rotation** in the Physical Display section to
freeze it (the keys turn off while paused); uncheck it to resume - it
always restarts the cycle at CPU rather than picking up mid-cycle.

The module's 4 onboard status LEDs (the small vertical strip on the
left side of the module) get a fixed decorative gradient as soon as the
display connects - red at the top, green at the bottom, with an
orange/yellow blend in the middle two - and just stay that way (they're
not tied to any live stat, unlike the keypad rotation above). Use the
**Status LED brightness** slider in the Physical Display section to dim
them (0-100%, defaults to 100%) - it scales all four LEDs' color
intensity down together while keeping the same red-to-green gradient,
and applies live while connected (dragging it doesn't spam the module -
the change is sent shortly after you stop moving the slider).

Only CPU, RAM, and one disk fit comfortably on the module's small
480x128 screen with three stacked bars - see `device_panel.py` if you
want to change the layout (e.g. cycle through multiple disks, or drop to
two bars for a bigger font).

## Files

| File | Purpose |
|---|---|
| `stats.py` | All system stats collection (`psutil`-based): CPU, RAM, disk, and a documented GPU stub. No GUI/tray dependency - reusable on its own. |
| `icon.py` | Generates the tray icon image (the color-coded fill ring). Also supplies the green/yellow/red threshold function shared with the physical display. |
| `cfa039xx.py` | The CFA039xx-N-VDxT packet-protocol driver (same one used by the teleprompter project), extended here with Progress Bar (command 51) and the remaining style-color (B/C) commands. |
| `device_panel.py` | Builds and updates the three progress-bar objects on the physical module. |
| `tray_app.py` | The app itself: tray icon + menu + Tkinter details window + physical-display connect controls. **Run this one.** |
| `pc_stats_monitor.log` | Created automatically next to `tray_app.py` on first run - a detailed log of every connect attempt, useful for diagnosing a Connect failure. Not included in the zip; appears once you run the app. |
| `tests/mock_device.py` | A protocol-accurate software simulator of the CFA039xx, for testing without real hardware. |
| `tests/test_device_panel.py` | Drives the real `DevicePanel` + driver against the simulator. |
| `tests/test_app_headless.py` | Drives the real app (real Tkinter, real tray icon) under Xvfb. |
| `tests/test_app_device_connect.py` | Clicks the real Connect/Disconnect button against the simulator end-to-end. |
| `tests/test_connect_race.py` | Regression test for a race that was caught and fixed during development - see below. |
| `tests/test_connect_result_race.py` | Regression test for a second, related connect-race bug found later on real hardware - see "Connect result race fix" below. |
| `tests/test_empty_text_object_fix.py` | Regression test for the real root cause of the connect failure found on real hardware - see "The real root cause" below. |
| `tests/test_keypad_rotation.py` | Regression test for the keypad LED color-rotation feature: the one-key-at-a-time wipe order/colors, the pause checkbox, and resume behavior. |
| `tests/test_status_led_brightness.py` | Regression test for the status LED brightness slider: gradient scaling math, and that the slider's value (including one set before connecting) reaches the device correctly. |
| `tests/test_write_retry.py` | Regression test for the write-timeout retry/conversion fix found on real hardware - see "Write-timeout crash fix" below. |
| `tests/test_module_detection.py` | Checks that auto-detect accepts both the CFA039A0 and CFA039B0, and skips other modules. |

## Adding GPU support

`stats.py`'s `get_gpu_stats()` currently returns an empty list on
purpose - wire in real data without touching any other file:

- **NVIDIA**: `pip install nvidia-ml-py`, then use `pynvml` -
  `nvmlDeviceGetUtilizationRates()` for load %, `nvmlDeviceGetMemoryInfo()`
  for VRAM, `nvmlDeviceGetTemperature()` for temp.
- **AMD / Intel / any vendor, Windows only**: Windows exposes GPU load
  through the same "GPU Engine" performance counters Task Manager's GPU
  tab reads from. The `wmi` package (`pip install wmi`) can query
  `Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine` for this
  without needing vendor-specific SDKs.

Once `get_gpu_stats()` returns real `GpuStats` objects, add a small
render loop in `tray_app.py`'s `_build_ui`/`update_stats` (mirroring how
disks are handled) and it'll show up in the details window automatically.
A fourth bar could go on the physical display too, though at that point
the module's 128px height gets tight - consider dropping the per-bar
height slightly, or cycling bars, in `device_panel.py`.

## Testing without a real desktop or a real module

The included tests drive the actual app under a virtual display
(`Xvfb`) with a minimal tray host (`stalonetray`) docked to it - the
tray icon really docks and updates rather than being mocked out - and
the actual `cfa039xx.py` driver against `tests/mock_device.py`, a
protocol-accurate simulator, over a `socat` virtual serial pair:

```bash
sudo apt install stalonetray socat   # or any lightweight X11 tray host

# virtual serial pair + simulator
socat -d -d pty,raw,echo=0,link=/tmp/ttyDEV pty,raw,echo=0,link=/tmp/ttyHOST &
python tests/mock_device.py /tmp/ttyDEV &

# virtual display + tray host
Xvfb :42 -screen 0 1024x768x24 &
DISPLAY=:42 stalonetray &

DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_device_panel.py
DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_app_headless.py
DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_app_device_connect.py
DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_connect_race.py
DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_connect_result_race.py
DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_keypad_rotation.py
DISPLAY=:42 PYSTRAY_BACKEND=xorg python tests/test_status_led_brightness.py
python tests/test_write_retry.py   # no serial port/Xvfb needed
python tests/test_module_detection.py   # no serial port/Xvfb needed
```

This was run during development and caught a real bug before delivery:
the silent startup auto-connect probes every real serial port on the
system, which can take a couple of seconds, and a manual Connect click
during that window used to be silently swallowed by an in-flight guard.
Fixed with a generation counter so the newest attempt (a real click)
always wins over a stale background one - `test_connect_race.py`
reproduces the exact race and confirms the fix.

## Connect result race fix (2026-08-17)

Found on real hardware while troubleshooting the same issue on the
Sound Effects Player app, which shares this exact connect-flow code:
clicking **Connect** could show "Connecting…" briefly and then silently
drop back to "Not connected" with no error message, even with the
module plugged in and visible in Device Manager.

The cause: each connect attempt runs on a background thread and reports
its result back via a queue, with a "generation counter" so a manual
click always wins over the silent startup auto-connect. The old code
put every attempt's result on one shared queue - if two attempts were
ever in flight together, whichever one's polling loop ran next could
grab the *other* attempt's result off that shared queue, including its
`is_auto` flag. Since the auto-connect's polling loop is deliberately
silent (no error popup) by design, a real manual-click failure handled
by the wrong loop got swallowed instead of shown.

Fixed by keying each attempt's result to its own generation number
instead of a shared queue, so one attempt's polling loop can never
consume another's result. `tests/test_connect_result_race.py` drives
this logic directly and confirms a manual failure always shows its
error popup, and a stale/superseded attempt never overwrites a real
connection. Purely a correctness fix to the Connect button's error
handling; the rest of the app is unchanged, and the full test suite
above still passes.

**Update:** that fix turned out not to be the actual root cause on the
real hardware that reported this - see "The real root cause" below,
found on the Sound Effects Player app but fixed identically here too
since both apps share the affected driver code.

## The real root cause (2026-08-17)

Diagnostic connect logging added to Sound Effects Player (after the
fix above didn't resolve that app's real-hardware symptom) revealed
the actual story: the connection itself was succeeding every time - a
later step, building the on-device display, was failing with
`command 0x2B error 3: Invalid command length / options`, because a
text object was being created with an empty string (zero text bytes on
the wire), which real hardware rejects outright but the software
simulator didn't enforce. This app's own `device_panel.py` doesn't
currently create text objects with empty strings (its progress bars
use a different command), so this exact crash didn't manifest here -
but the fix was applied to this app's identical `cfa039xx.py` anyway,
since any future feature that does would hit the same wall. Fixed in
`new_text_object()`/`modify_text_object()` by substituting a single
space for an empty string before it's ever sent (renders as
effectively blank). `tests/test_empty_text_object_fix.py` confirms
this, and the mock device was updated to enforce the same rejection
real hardware does, so this class of bug is now caught by testing.

A second, compounding bug is why no error message ever appeared even
when one should have: `_handle_device_error()` set a "Display error:
..." status message and then immediately called the disconnect
cleanup, which unconditionally overwrote that same status var back to
"Not connected" moments later - both synchronous, before the window
ever repainted, so the real message was never visible. Fixed by having
the disconnect cleanup accept the final status text as a parameter
instead of always hard-coding "Not connected", and added a popup for
this class of error too (previously status-text only).

## Latency fix (2026-08-17)

Found while building a different CFA039xx app that shares this same
driver: every command/keypress round trip was paying an extra ~200ms of
unnecessary latency. `cfa039xx.py`'s reader thread read the serial port
with `self._ser.read(256)` - pyserial's `read(n)` blocks until `n` bytes
arrive *or the read timeout expires*, it doesn't return early just
because a smaller packet already showed up, and our packets are almost
always well under 256 bytes. Fixed by reading 1 byte first (only blocks
when the link is genuinely idle), then draining whatever's already
buffered. Round-trip latency dropped from ~200ms to under 1ms - the
keypad rotation and stats pushes should feel snappier on real hardware
than before. Purely a latency fix; no behavior change, and the full test
suite above still passes.

## Write-failure crash fix (2026-08-17)

Found on Sound Effects Player (which shares this driver) once the empty-
text-object fix above let Connect get further: real hardware raised raw
pyserial exceptions mid-command, straight out of a plain
`self._ser.write(...)` call - in two different flavors across two
separate reports: `serial.SerialTimeoutException` ("Write timeout") and,
separately, a plain `serial.SerialException` wrapping a raw Windows
`WriteFile` failure ("The device does not recognize the command" /
WinError 22). Both are known pyserial/Windows quirks with USB-CDC
virtual COM ports (`SerialTimeoutException` is actually a subclass of
`SerialException`, so they're the same underlying problem surfacing two
ways), not necessarily a sign the link is actually dead. Nothing caught
either of these anywhere, so either one escaped past every
`except (CFA039xxError, CFA039xxTimeout)` in the app and crashed as an
unhandled Tkinter callback exception instead of being shown as a normal
device error - which also left the status bar stuck on "Connecting…"
since the code that would have reset it never got to run.

Fixed inside the driver itself, so every app that uses it benefits
automatically: `cfa039xx.py` now retries a stuck write a couple of times
on any `serial.SerialException` before giving up, and converts a
persistent failure into the same `CFA039xxTimeout` every caller already
knows how to handle - so neither flavor can escape uncaught, regardless
of which command hit it. `tests/test_write_retry.py` drives
`_write_with_retry()` directly with a fake serial stub (no
real/simulated port needed) and confirms, for both exception flavors: a
transient failure that clears up within a couple of retries is invisible
to the caller, and a failure that never clears up comes out as
`CFA039xxTimeout`, never a raw pyserial exception.

**Follow-up (2026-08-17):** on real hardware, 3 immediate back-to-back
retries with no delay between them all failed the same way - an instant
retry alone wasn't enough. Bumped to 5 attempts with a short 150ms delay
between them, plus a best-effort `reset_output_buffer()` call before
each retry (safe even if the port doesn't support it) in case a stuck
OS-level output buffer was part of what was blocking the next write.
`tests/test_write_retry.py` now also confirms the buffer-reset is
attempted between retries and that a broken one can't derail a
successful retry. This was found and fixed on Sound Effects Player,
which shares this driver, and applied identically here.

**Second follow-up (2026-08-17):** even 5 delayed retries weren't
enough - the write failed all 5 times, identically, every round. The
failure consistently happened only on the very first command 0x2B
(TrueType Fonts) call with real text after connecting, never on earlier
commands or on an empty-text 0x2B call (a separate, already-fixed
issue) - consistent with (unconfirmed) the module needing real but
bounded time to warm up its font renderer the first time it's asked to
draw actual text. Bumped to 15 attempts with a 300ms delay (up to ~4
seconds total), and added attempt-level logging inside `cfa039xx.py`
itself (success/failure, elapsed time) so a future log capture has hard
evidence either way. Found and fixed on Sound Effects Player, applied
identically here.
