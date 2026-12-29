# CFA039xx Teleprompter

A desktop teleprompter for the Crystalfontz **CFA039xx-N-VDNT** (480x128
Intelligent TFT display module, 6-key keypad). Type or paste a script,
press Play, and the script scrolls word-by-word on both your screen and
the physical module, with the current word highlighted. Font size and
how many words are shown at once are both adjustable live.

CFA039xx-N-V covers both the CFA039A0-N-V and CFA039B0-N-V modules.

Built from `cfa039a0-command-reference031925.pdf` and the
`CFA039A0-N-VDxT` datasheet (hardware h1v4 / firmware f1v0).

## Files

| File | Purpose |
|---|---|
| `cfa039xx.py` | Standalone driver for the module's packet protocol (CRC16, packet framing, graphics/text/keypad commands). No GUI dependency - reusable in other scripts. |
| `teleprompter_app.py` | The Tkinter application: script box, playback controls, live preview, and the windowing/highlight logic. **Run this one.** |
| `tests/` | A protocol-level integration test (`test_driver.py`), a headless GUI test (`test_app_headless.py`), a regression test for the empty-text-object fix (`test_empty_text_object_fix.py`, see changelog item 5), and a regression test for the write-timeout crash fix (`test_write_retry.py`, see changelog item 6), all run against a software simulator of the module (`tests/mock_device.py`) so the logic can be verified without hardware attached. |

## Setup

```bash
pip install -r requirements.txt
python teleprompter_app.py
```

Tkinter ships with most Python installers (on Debian/Ubuntu, if it's
missing: `sudo apt install python3-tk`).

## Using it

1. Plug the CFA039xx-N-VDNT in over USB (it enumerates as a virtual COM
   port / `/dev/ttyACMx`).
2. In the app, leave the port on **Auto-detect** (it probes every serial
   port and asks each one to identify itself) or pick the exact COM port,
   then click **Connect**.
3. Paste your script into the text box.
4. Click **▶ Play**, or press the green **✓ (tick)** button on the module
   itself - both do the same thing.

While connected, the module's own keys act as a remote:

| Key | Action |
|---|---|
| ✓ tick (center) | Play / Pause |
| ✖ cross | Stop and rewind to the start |
| ◀ / ▶ | Step one word back/forward (while paused) |
| ▲ / ▼ | Speed up / slow down |

**Font size** and **Words shown** can be changed at any time, including
mid-playback - the display re-lays-out immediately. **Highlight color…**
opens a color picker for the current word's highlight color.

The on-screen **Preview** panel always mirrors exactly what's on the
physical display (or what would be, if no module is connected yet), so
you can write and test scripts without the hardware attached.

## How it talks to the module

`cfa039xx.py` implements the module's packet protocol directly:

- **CRC16**: the exact reflected CRC (poly `0x8408`, seed `0xFFFF`, result
  complemented, sent LSB-first) used by Crystalfontz's own Arduino
  library for this module. The 256-entry table generated from that
  polynomial was checked byte-for-byte against the table in the official
  library source before this was trusted.
- **Connection**: auto-detects the module by opening each serial port on
  the system and asking for its module info (command 1); a port is only
  considered a match if the response contains `CFA039A0` or `CFA039B0`.
- **Text rendering**: each visible word is its own True-Type text
  graphics object (command 0x2B), positioned left-to-right using the
  pixel width the module itself reports back after each create/update -
  so layout is correct regardless of font or word length. The currently
  "spoken" word is recolored via the per-object Text-A color style
  (command 0x28, sub 22).
- **Efficient updates**: the module is put into manual display-update
  mode at connect time. Advancing to the next word within the same
  10-word (or however many) window only recolors two text objects and
  flushes once; a full reflow only happens when the visible window
  actually needs to shift or when the script has been re-tokenized/word
  count changed. A render call where nothing changed sends nothing at
  all.
- **Keypad**: command 23 enables press-event reporting for all six keys;
  the app polls for report packets every 50ms and maps them to the
  actions in the table above.

## Testing without hardware

```bash
# terminal 1: create a virtual serial port pair and run the simulator
socat -d -d pty,raw,echo=0,link=/tmp/ttyDEV pty,raw,echo=0,link=/tmp/ttyHOST &
python tests/mock_device.py /tmp/ttyDEV &

# terminal 2: point the driver test at the "host" side of the pair
python tests/test_driver.py
python tests/test_app_headless.py   # requires Xvfb if no display is attached
python tests/test_empty_text_object_fix.py
python tests/test_write_retry.py    # no serial port/Xvfb needed
python tests/test_module_detection.py   # no serial port/Xvfb needed
```

Both were used during development to verify: CRC correctness, RGB565
conversion against the datasheet's own worked example, connect/handshake,
text object create/modify/move/recolor, error-response handling, keypad
report delivery end-to-end (including the module's tick-button triggering
Play through the exact same code path a real button press would), and
that unchanged frames produce zero redundant traffic to the module.

## Notes / things you may want to tune

- Default colors: white text, yellow-green highlight (`#E6FF00`) on a
  black background. Change `COLOR_WHITE`/background in
  `_configure_after_connect` or via the in-app color picker.
- If a line is wider than the 480px display at your chosen font size /
  word count, the module auto-pans that line left/right so the current
  word always stays fully visible instead of being clipped - the status
  bar just lets you know it's happening.
- The CFA039xx-N-VDNT (this variant) has no touchscreen, so touch/Button
  graphics-object commands in the command reference aren't used here;
  only the physical 6-key keypad and True-Type text objects are needed
  for a teleprompter.

## Changelog (post real-hardware testing)

Three issues only showed up once this was run against an actual module
(the dev environment only had a protocol-accurate software simulator, no
physical unit):

1. **"Access is denied" on connect.** This is Windows refusing to open
   the COM port because something else (in Aaron's case, Crystalfontz
   cfTest) already had it open - not a driver bug. `connect()` now gives
   a specific, actionable message for this case instead of a raw
   `PermissionError` traceback.
2. **Words ran together with no visible gap.** The module measures a
   text object's width from the rendered glyph ink extents, so a
   trailing space contributes zero width and gets silently trimmed -
   packing the next word right up against it. Fixed by measuring the
   width of a space *between* two glyphs instead (which isn't trimmed)
   and adding that gap explicitly between words during layout, rather
   than relying on an embedded trailing space.
3. **Playback felt janky, not fluid.** The word window used to
   continuously re-center on the current word, which meant it shifted by
   one word on almost every tick once past the first page - forcing a
   full 10-object redraw (move + rewrite + recolor, ×10) on nearly every
   single word over a serial link. Windows are now page-aligned (words
   0-9, then 10-19, ...): a full redraw only happens once per page, and
   every other word-advance in between is just 2 cheap recolor commands.
4. **(2026-08-17) Every command/keypress round trip was paying an extra
   ~200ms of unnecessary latency.** Found while building a different
   CFA039xx app that shares this same driver. `cfa039xx.py`'s reader
   thread read the serial port with `self._ser.read(256)` - pyserial's
   `read(n)` blocks until `n` bytes arrive *or the read timeout expires*,
   it doesn't return early just because a smaller packet already showed
   up, and our packets are almost always well under 256 bytes. Fixed by
   reading 1 byte first (only blocks when the link is genuinely idle),
   then draining whatever's already buffered. Round-trip latency dropped
   from ~200ms to under 1ms - the remote keypad and word-highlighting
   should feel noticeably snappier on real hardware than before.
5. **(2026-08-17) Creating a text object with an empty string is
   rejected by real hardware.** Found on the Sound Effects Player app,
   which shares this driver: `new_text_object()`/`modify_text_object()`
   with `text=""` sends zero text bytes, which real hardware rejects
   with `command 0x2B error 3: Invalid command length / options` (the
   software simulator didn't enforce this). The teleprompter itself
   never creates a text object with an empty string - every word slot
   always has real text - so this never showed up here, but the fix
   (substituting a single space for an empty string before it's ever
   sent) was applied to this copy of `cfa039xx.py` too for consistency,
   along with `tests/test_empty_text_object_fix.py` and a matching
   check in `tests/mock_device.py` so a future feature that blanks a
   word slot won't hit the same wall silently.
6. **(2026-08-17) Raw pyserial write exceptions could crash the app
   uncaught.** Found on the Sound Effects Player app right after fix 5
   above let Connect get further on real hardware, in two separate
   reports: pyserial on Windows raised `serial.SerialTimeoutException`
   ("Write timeout") from a plain `write()` call on a USB-CDC virtual
   COM port, and separately a plain `serial.SerialException` wrapping a
   raw Windows `WriteFile` failure ("The device does not recognize the
   command" / WinError 22). Both are known pyserial/Windows quirks -
   `SerialTimeoutException` is actually a subclass of `SerialException`,
   so they're the same underlying problem surfacing two ways - not
   necessarily a sign the link is actually dead (the very next write
   often succeeds immediately). Nothing caught either of these, so
   either one escaped past every
   `except (CFA039xxError, CFA039xxTimeout)` and crashed as an
   unhandled callback exception instead of being handled like any
   other device error. Fixed inside the driver: `cfa039xx.py` now
   retries a stuck write a couple of times on any
   `serial.SerialException`, then converts a persistent failure into
   the same `CFA039xxTimeout` every caller already handles - neither
   flavor can escape uncaught anymore.
   `tests/test_write_retry.py` confirms this with a fake serial stub
   (no real/simulated port needed), for both exception flavors. The
   teleprompter hasn't shown this symptom itself, but it shares this
   exact driver code, so the fix was applied here too.
   **Follow-up (2026-08-17):** real hardware then showed 3 immediate
   back-to-back retries all failing the same way, so `attempts` was
   raised to 5 with a 150ms delay between each, plus a best-effort
   `reset_output_buffer()` call before each retry - both applied here
   too for consistency. **Second follow-up (2026-08-17):** even 5
   delayed retries weren't enough - the failure was consistently
   happening only on the very first real-text command 0x2B call after
   connecting, suggesting (unconfirmed) the module needs real but
   bounded time to warm up its font renderer the first time it's asked
   to draw actual text. Bumped to 15 attempts with a 300ms delay (up to
   ~4 seconds total), plus attempt-level logging inside `cfa039xx.py`
   itself - applied here too for consistency.
   **Third follow-up (2026-08-17):** a full log capture disproved the
   "font renderer warm-up" theory above - the teleprompter draws text
   constantly via this exact command and has never shown this symptom,
   which wouldn't be true if the module genuinely needed a one-time
   warm-up. What the log actually showed: after the first write failure,
   every subsequent write (any command) failed identically for the rest
   of the session - a dead Windows COM port handle, not a slow device -
   and the app's own error-cleanup path kept independently repeating the
   full retry gauntlet for each doomed command afterward, turning one
   real failure into almost a minute of a frozen-looking app. Fixed by
   having `_write_with_retry()` try one port reopen (a fresh OS handle)
   right after the first failure, and mark the connection disconnected
   immediately once every attempt is exhausted so later commands fail
   fast instead of repeating the same dead end. Found and fixed on Sound
   Effects Player (see its README for the full write-up), applied here
   too for consistency - the teleprompter hasn't shown any of this
   itself, but shares the exact same driver code.
