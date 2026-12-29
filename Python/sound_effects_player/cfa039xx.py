"""
cfa039xx.py

Low-level and high-level driver for the Crystalfontz CFA039xx-N-VDxT
(480x128 Intelligent TFT display module with 6-key keypad).

Implements the packet-based protocol documented in:
  "CFA039A0-N-VDXT COMMAND REFERENCE" (Document Release Date 2025-02-27,
   Hardware h1v4 / Firmware f1v0)

Packet format (all multi-byte fields little-endian unless noted):

    [type(1)] [data_length(1)] [data(0-124)] [crc16(2, LSB first)]

    type bits 0-6 = command / response / report code
    type bits 7-8 = packet class:
        00 = host -> module command
        01 = module -> host success response  (command | 0x40)
        10 = module -> host report             (report code | 0x80)
        11 = module -> host error response     (command | 0xC0)

The CRC16 algorithm below is the exact algorithm used by Crystalfontz's
own official Arduino library for this module (CFA039xx-N-V.cpp,
`getCRC()`): a reflected CRC-16 with polynomial 0x8408, seed 0xFFFF, and
the result is bitwise-inverted (one's complement) before being sent,
LSB first. This was independently verified in this project by generating
a lookup table from the 0x8408 polynomial and confirming it is byte-for-
byte identical to the table shipped in the official library source.

Author: generated for Aaron / Crystalfontz teleprompter project.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

import serial
import serial.tools.list_ports

# Named independently of any specific app so this shared driver file
# behaves the same everywhere it's copied. If the app that imports this
# module has already called logging.basicConfig() (all three CFA039xx
# apps in this project log to a local .log file - see each app's
# tray_app.py/teleprompter_app.py), these records land in that same
# file automatically via normal logger propagation; if not, they're
# silently dropped (Python's logging default), so this is always safe
# to leave in.
_log = logging.getLogger("cfa039xx")


# --------------------------------------------------------------------------
# CRC16 (Crystalfontz packet CRC - verified against official library table)
# --------------------------------------------------------------------------

def _build_crc_table(poly: int = 0x8408) -> List[int]:
    table = []
    for byte in range(256):
        crc = byte
        for _ in range(8):
            if crc & 1:
                crc = (crc >> 1) ^ poly
            else:
                crc >>= 1
        table.append(crc & 0xFFFF)
    return table


_CRC_TABLE = _build_crc_table()


def crc16(data: bytes) -> int:
    """Crystalfontz packet CRC16 over `data`, already complemented."""
    crc = 0xFFFF
    for b in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    return (~crc) & 0xFFFF


# --------------------------------------------------------------------------
# Colors
# --------------------------------------------------------------------------

def rgb_to_565(r: int, g: int, b: int) -> int:
    """Convert 8-bit-per-channel RGB to RGB565 (verified against the
    datasheet's worked example: #FFFD95 -> 0xFFF2)."""
    r5 = (r >> 3) & 0x1F
    g6 = (g >> 2) & 0x3F
    b5 = (b >> 3) & 0x1F
    return (r5 << 11) | (g6 << 5) | b5


def hex_to_565(hex_color: str) -> int:
    hex_color = hex_color.lstrip("#")
    r = int(hex_color[0:2], 16)
    g = int(hex_color[2:4], 16)
    b = int(hex_color[4:6], 16)
    return rgb_to_565(r, g, b)


COLOR_BLACK = rgb_to_565(0, 0, 0)
COLOR_WHITE = rgb_to_565(255, 255, 255)
COLOR_YELLOW = rgb_to_565(255, 230, 0)
COLOR_GREEN = rgb_to_565(60, 230, 90)
COLOR_GRAY = rgb_to_565(150, 150, 150)


# --------------------------------------------------------------------------
# Command numbers used by this driver (see command reference for full set)
# --------------------------------------------------------------------------

CMD_CLEAR_DISPLAY = 6
CMD_LED_CONTROL = 14
CMD_KEYPAD_REPORTING = 23
CMD_KEYPAD_POLL = 24
CMD_INTERFACE_OPTIONS = 33
CMD_GRAPHICS_CORE = 40
CMD_TRUE_TYPE_FONTS = 43
CMD_PROGRESS_BAR = 51
CMD_PING = 0
CMD_MODULE_INFO = 1

# command 40 subcommands
GFX_SET_OPTIONS = 0
GFX_MANUAL_UPDATE = 1
GFX_SET_BACKGROUND_COLOR = 2
GFX_REMOVE_OBJECT = 10
GFX_MOVE_OBJECT = 11
GFX_SET_TOUCH_REPORTING = 12
GFX_SET_ZINDEX = 13
STYLE_FONT_SLOT = 15
STYLE_FONT_SIZE = 16
STYLE_CORNER_RADIUS = 17
STYLE_OPACITY = 18
STYLE_FILL_A = 19
STYLE_BORDER_A = 20
STYLE_CONTROL_A = 21
STYLE_TEXT_A = 22
STYLE_FILL_B = 23
STYLE_BORDER_B = 24
STYLE_CONTROL_B = 25
STYLE_TEXT_B = 26
STYLE_FILL_C = 27
STYLE_BORDER_C = 28
STYLE_CONTROL_C = 29
STYLE_TEXT_C = 30

# command 43 (true type font) subcommands
TTF_LOAD_FONT = 0
TTF_UNLOAD_FONT = 1
TTF_NEW_TEXT_OBJECT = 2
TTF_MODIFY_TEXT_OBJECT = 3

# command 51 (progress bar) subcommands
PROGRESS_BAR_NEW_OR_FLAGS = 0
PROGRESS_BAR_SET_OR_READ_VALUE = 1
# option flags for "New Progress Bar Object" (command 51 sub 0)
PROGRESS_BAR_OPT_PERCENTAGE = 0x04  # appends "%" to the displayed value
PROGRESS_BAR_OPT_VALUE_LEFT = 0x08
PROGRESS_BAR_OPT_VALUE_RIGHT = 0x10

# Keypad activity codes (report packet data[0], command 23/report type 0x80)
KEY_NONE = 0
KEY_UP_PRESSED = 1
KEY_DOWN_PRESSED = 2
KEY_LEFT_PRESSED = 3
KEY_RIGHT_PRESSED = 4
KEY_TICK_PRESSED = 5     # green checkmark - center / "select" / "play" button
KEY_CROSS_PRESSED = 6    # red X - "cancel" / "stop" button
KEY_UP_RELEASED = 7
KEY_DOWN_RELEASED = 8
KEY_LEFT_RELEASED = 9
KEY_RIGHT_RELEASED = 10
KEY_TICK_RELEASED = 11
KEY_CROSS_RELEASED = 12

REPORT_TYPE_KEYPAD = 0x80

# Keypad LED bitmask (command 14 data[1] - which keys' RGB LEDs to update)
KEYPAD_LED_UP = 0x01
KEYPAD_LED_TICK = 0x02
KEYPAD_LED_CROSS = 0x04
KEYPAD_LED_LEFT = 0x08
KEYPAD_LED_RIGHT = 0x10
KEYPAD_LED_DOWN = 0x20
KEYPAD_LED_ALL = 0x3F

# Onboard status LED bitmask (command 14 data[0] - bits 0-3, ordered top
# to bottom; bits 4-7 are the optional external H3-header LEDs, not used
# here)
STATUS_LED_TOP = 0x01
STATUS_LED_2ND = 0x02
STATUS_LED_3RD = 0x04
STATUS_LED_BOTTOM = 0x08
STATUS_LED_ONBOARD_ALL = 0x0F

# Module names accepted by auto-detect, as reported by command 1.
SUPPORTED_MODULES = ("CFA039A0", "CFA039B0")

DISPLAY_WIDTH = 480
DISPLAY_HEIGHT = 128

ERROR_CODES = {
    0: "No error", 1: "Unknown command", 2: "Unknown command",
    3: "Invalid command length / options", 4: "Writing flash memory failed",
    5: "Reading flash memory failed", 6: "FBSCAB not present at index",
    7: "FBSCAB did not reply to request", 8: "Storage access failed",
    9: "Device not inserted or is unreadable",
    10: "File does not exist, or filename is invalid",
    11: "Storage access failed", 12: "Could not read from the device",
    13: "Could not write to the device", 14: "File format is invalid",
    15: "File is already opened", 16: "Invalid operation",
    17: "File is not currently opened", 18: "Stream error",
    19: "Location is out of display bounds", 20: "Video file is not open",
    21: "Image stream timeout", 22: "Pin configuration error",
    23: "Interface is not enabled", 24: "Interface is currently in use",
    25: "End of file reached", 26: "No storage space left on the device",
    30: "Out of RTOS/graphics memory", 31: "Object ID number already in use",
    32: "Object ID number not in use", 33: "All object ID numbers are used",
    35: "Incorrect graphics object type", 37: "Image already loaded",
    38: "A font has not been loaded in specified slot",
    39: "Font slot is already in use",
}


class CFA039xxError(Exception):
    """Raised when the module returns a command error response."""

    def __init__(self, command: int, error_code: int):
        self.command = command
        self.error_code = error_code
        msg = ERROR_CODES.get(error_code, "Unknown error code")
        super().__init__(f"command 0x{command:02X} error {error_code}: {msg}")


class CFA039xxTimeout(Exception):
    """Raised when the module does not acknowledge a command in time."""


def is_supported_module(version_string: str) -> bool:
    """True if a module info string (command 1) is from a module this
    driver supports, e.g. "CFA039A0-N-VDxT:h1v4,f1v0"."""
    return any(name in version_string for name in SUPPORTED_MODULES)


def _describe_connect_failure(candidates: List[str], last_error: Optional[Exception]) -> str:
    """Turn a raw pyserial/OS exception into a message that actually tells
    the user what to do next, instead of a bare traceback."""
    base = f"Could not find a CFA039xx-N-V module on any serial port. Tried: {candidates}."
    if last_error is None:
        return base + " No ports were available to try."

    text = str(last_error)
    is_permission_denied = isinstance(last_error, PermissionError) or "access is denied" in text.lower() or "permissionerror" in text.lower()
    is_not_found = isinstance(last_error, FileNotFoundError) or "could not open port" in text.lower() and "denied" not in text.lower()

    if is_permission_denied:
        hint = (
            "The port exists but access was denied - something else already has it open. "
            "Close any other program using it first (Crystalfontz cfTest / CFA Utilities, "
            "the Arduino IDE's Serial Monitor, PuTTY, a terminal, or another CFA039xx app "
            "from this project - Teleprompter, PC Stats Monitor, or another running copy of "
            "this one), then click Connect again. On Windows, also check Device "
            "Manager to make sure no other process/driver has claimed the port."
        )
    elif is_not_found:
        hint = (
            "The port could not be opened at all - double check the module is plugged in and "
            "showing up in Device Manager (Windows) or `ls /dev/tty*` (macOS/Linux), and that "
            "you selected the right port."
        )
    else:
        hint = "Check the cable/connection and that the module is powered on, then try again."

    return f"{base} {hint} (Last error: {last_error})"


# --------------------------------------------------------------------------
# Packet framing helpers
# --------------------------------------------------------------------------

def build_packet(cmd: int, data: bytes = b"") -> bytes:
    if not (0 <= cmd <= 0x3F):
        raise ValueError("command number must be 0-63")
    if len(data) > 124:
        raise ValueError("packet data must be 0-124 bytes")
    payload = bytes([cmd, len(data)]) + data
    crc = crc16(payload)
    return payload + bytes([crc & 0xFF, (crc >> 8) & 0xFF])


class _PacketReassembler:
    """Feed raw serial bytes in; get back complete, CRC-validated packets."""

    def __init__(self):
        self._buf = bytearray()

    def feed(self, chunk: bytes) -> List[Tuple[int, bytes]]:
        self._buf.extend(chunk)
        out = []
        while True:
            if len(self._buf) < 2:
                break
            dlen = self._buf[1]
            total = 2 + dlen + 2
            if len(self._buf) < total:
                break
            payload = bytes(self._buf[:2 + dlen])
            crc_lo, crc_hi = self._buf[2 + dlen], self._buf[3 + dlen]
            recv_crc = crc_lo | (crc_hi << 8)
            del self._buf[:total]
            if crc16(payload) != recv_crc:
                # Corrupt / desynced packet - drop it and keep scanning.
                # (A resync-by-one-byte strategy could be added, but CRC
                # failures should be rare on a wired USB connection.)
                continue
            ptype = payload[0]
            data = payload[2:]
            out.append((ptype, data))
        return out


# --------------------------------------------------------------------------
# Device driver
# --------------------------------------------------------------------------

@dataclass
class ModuleInfo:
    version_string: str
    hardware: str
    firmware: str


class CFA039xx:
    """High-level driver for the CFA039xx-N-VDxT display module."""

    MEASURE_OBJECT_ID = 250  # reserved scratch object id for text measurement

    def __init__(self, baudrate: int = 115200, timeout: float = 0.2):
        self._baudrate = baudrate
        self._timeout = timeout
        self._ser: Optional[serial.Serial] = None
        self._reassembler = _PacketReassembler()
        self._response_q: "queue.Queue[Tuple[int, bytes]]" = queue.Queue()
        self._report_q: "queue.Queue[Tuple[int, bytes]]" = queue.Queue()
        self._reader_thread: Optional[threading.Thread] = None
        self._stop_flag = threading.Event()
        self._send_lock = threading.Lock()
        self.port: Optional[str] = None
        self.info: Optional[ModuleInfo] = None

    # -- connection -------------------------------------------------------

    @staticmethod
    def list_candidate_ports() -> List[str]:
        return [p.device for p in serial.tools.list_ports.comports()]

    def connect(self, port: Optional[str] = None) -> str:
        """Connect to the module. If `port` is None, probe every available
        serial port and pick the first one that identifies itself as a
        CFA039xx-N-V module. Returns the port name used."""
        candidates = [port] if port else self.list_candidate_ports()
        if not candidates:
            raise CFA039xxTimeout("No serial ports found on this system.")

        last_error: Optional[Exception] = None
        for candidate in candidates:
            try:
                self._open_port(candidate)
                info = self._read_module_info()
                if not is_supported_module(info.version_string) and port is None:
                    # Doesn't look like our module - keep probing, unless
                    # the user explicitly asked for this exact port.
                    self._close_port()
                    continue
                self.info = info
                self.port = candidate
                self._configure_after_connect()
                return candidate
            except Exception as exc:  # noqa: BLE001 - probing, keep going
                last_error = exc
                self._close_port()
                continue
        raise CFA039xxTimeout(_describe_connect_failure(candidates, last_error))

    def _open_port(self, port: str):
        # write_timeout bounds a stuck write instead of relying on
        # pyserial's documented (but, on Windows/USB-CDC, not always
        # honored) "write_timeout=None means block forever" behavior -
        # see the note on _write_with_retry() below for why this matters.
        self._ser = serial.Serial(
            port, baudrate=self._baudrate, timeout=self._timeout, write_timeout=2.0
        )
        self._stop_flag.clear()
        self._reassembler = _PacketReassembler()
        self._reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self._reader_thread.start()

    def _close_port(self):
        self._stop_flag.set()
        if self._reader_thread and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=1.0)
        if self._ser:
            try:
                self._ser.close()
            except Exception:
                pass
        self._ser = None

    def close(self):
        if self._ser:
            try:
                self.clear_display()
            except Exception:
                pass
        self._close_port()

    def is_connected(self) -> bool:
        return self._ser is not None and self._ser.is_open

    def _configure_after_connect(self):
        # Enable USB command interpreter + report + error packets.
        self.send_command(CMD_INTERFACE_OPTIONS, bytes([1, 0x0F]))
        # Report presses for all six keys (not releases - we don't need them).
        self.send_command(CMD_KEYPAD_REPORTING, bytes([0x3F, 0x00]))
        # Manual display update mode so multi-object redraws are atomic.
        self.send_command(CMD_GRAPHICS_CORE, bytes([GFX_SET_OPTIONS, 0x01]))
        self.clear_display()

    # -- low level ----------------------------------------------------

    def _reader_loop(self):
        # NOTE: pyserial's read(n) blocks until either n bytes have
        # arrived OR the port's read timeout expires - it does NOT
        # return early just because *some* bytes are already available.
        # Our packets are almost always much smaller than 256 bytes, so
        # a naive `self._ser.read(256)` would pay the full read timeout
        # (~0.2s) on nearly every packet: it reads the small packet
        # immediately, then blocks the rest of the timeout waiting for
        # the 256 bytes to fill before returning. Reading 1 byte first
        # (which blocks only when the link is genuinely idle) and then
        # draining whatever else is already buffered (in_waiting, which
        # never blocks) avoids that - real per-command/per-keypress
        # latency drops from ~200ms to a few ms.
        while not self._stop_flag.is_set():
            try:
                first = self._ser.read(1)
                if first:
                    first += self._ser.read(self._ser.in_waiting)
                chunk = first
            except (serial.SerialException, OSError):
                break
            if not chunk:
                continue
            for ptype, data in self._reassembler.feed(chunk):
                cls = ptype & 0xC0
                if cls == 0x80:
                    self._report_q.put((ptype, data))
                else:
                    self._response_q.put((ptype, data))

    def _try_reopen_port(self) -> bool:
        """Best-effort: close and reopen the port under the same name, to
        get a fresh OS-level handle. Called by _write_with_retry() below
        after the very first write failure of a given command, since a
        real-hardware log capture (2026-08-17) showed this pattern: once
        any write fails, retrying into the *same* handle has never once
        recovered on its own - every subsequent write, on any command,
        fails identically for the rest of the session. A fresh handle is
        the only thing that has a real chance of clearing whatever
        Windows-side state caused the original failure (this does
        nothing for the module's own internal state, e.g. if it actually
        rebooted rather than just the OS handle glitching - a caller
        that's still broken after this should treat it like any other
        CFA039xxTimeout and have the user reconnect from scratch).
        Never raises; returns whether the reopen itself succeeded (not
        whether writes resume working)."""
        port = self.port
        if not port:
            return False
        try:
            self._stop_flag.set()
            if self._reader_thread and self._reader_thread.is_alive():
                self._reader_thread.join(timeout=1.0)
            try:
                self._ser.close()
            except Exception:
                pass
            self._open_port(port)
            return True
        except Exception as exc:
            _log.warning("reopen of %s failed: %s", port, exc)
            return False

    def _write_with_retry(self, packet: bytes, cmd: int, attempts: int = 15, retry_delay: float = 0.3):
        """Write a packet to the port, retrying on a low-level write
        failure.

        Found on real hardware, in two different flavors: pyserial on
        Windows can raise `serial.SerialTimeoutException` ("Write
        timeout") from a USB-CDC virtual COM port even with a generous
        write_timeout set, and separately a plain `serial.SerialException`
        wrapping a raw Windows `WriteFile` failure (e.g. "The device does
        not recognize the command" / WinError 22, seen when the port's
        underlying handle glitches - a USB re-enumeration, a power-
        management blip, etc.). Both are known pyserial/Windows quirks
        with USB-CDC ports, not something this driver can prevent
        outright, and both are usually transient - the very next write
        often succeeds immediately, or the caller can reconnect and carry
        on. `SerialTimeoutException` is actually a subclass of
        `SerialException`, so catching the broader class here covers both.
        Previously neither was caught anywhere, so either one escaped
        past every `except (CFA039xxError, CFA039xxTimeout)` in the app
        and crashed the whole call (e.g. mid-way through building a
        screen's worth of objects) instead of being handled like any
        other device error.

        Found on real hardware again, this time surviving the fix above:
        3 immediate back-to-back retries with no gap between them all
        failed the same way (real hardware log: "after 3 attempts...
        last error: Write timeout"). A short 150ms delay + 5 attempts
        still wasn't enough on a further round: every single retry kept
        failing identically, on the very first command 0x2B (TrueType
        Fonts) call after connecting - never on any of the earlier
        commands in the same connect sequence (interface options,
        keypad reporting, graphics options, clear display, font size,
        background color), and never on a command 0x2B call carrying an
        *empty* payload (which gets a fast, normal protocol-level error
        response instead of a write failure - see the empty-text-object
        fix elsewhere in this file). That pattern is consistent with the
        module needing real, but bounded, time to prepare its font
        renderer/cache the first time it's actually asked to draw real
        text - unconfirmed, but well-motivated by what's been observed
        so far - so this now waits considerably longer (up to ~4
        seconds total) rather than giving up after under a second.
        Still includes a best-effort `reset_output_buffer()` before each
        retry in case a stuck OS-level output buffer is also part of
        what's blocking the next write. Converting a persistent failure
        into the same CFA039xxTimeout every caller already knows how to
        handle means it can no longer escape uncaught either way, and a
        caller that gets CFA039xxTimeout back after this already knows
        to disconnect/show an error rather than assume the link is
        still good.

        A full real-hardware log capture (2026-08-17, with the
        attempt-level logging above already in place) showed two more
        things worth fixing here directly:

        1. Once a write fails even once, it has never been observed to
           recover just by writing into the *same* handle again - every
           attempt after the first, in every real capture so far, fails
           identically. So after the very first failure of a given
           command, this now tries exactly one `_try_reopen_port()` (a
           plain close+reopen of the same port name, to get a fresh OS
           handle) before continuing to retry - a real chance at
           recovery instead of just hoping the 14 remaining attempts
           into the same dead handle do something different.
        2. Once every attempt (including the reopen) is exhausted, the
           same log showed *every other command sent afterward* -
           several more text objects, several style/color commands, a
           clear-display call, all part of the app's own error-cleanup
           path - independently repeating the *entire* 15-attempt/~4s
           gauntlet, one after another, for close to a minute of a
           frozen-looking app before the error dialog finally appeared.
           Each of those was doomed for the exact same reason as the
           first. So a final give-up here now also closes the port
           (`_close_port()`) before raising - every subsequent
           `send_command()` call this session hits the existing
           `is_connected()` check at its top and fails immediately
           instead of repeating this same multi-second dead-end, which
           is exactly what a caller receiving CFA039xxTimeout was
           already expected to do (disconnect) - this just makes it
           true immediately rather than only after the app gets around
           to calling `close()` itself."""
        last_exc: Optional[Exception] = None
        start = time.monotonic()
        reopened = False
        for attempt in range(attempts):
            try:
                self._ser.write(packet)
                if attempt > 0:
                    _log.info(
                        "write of command 0x%02X succeeded on attempt %d/%d after %.2fs",
                        cmd, attempt + 1, attempts, time.monotonic() - start,
                    )
                return
            except serial.SerialException as exc:
                last_exc = exc
                _log.warning(
                    "write of command 0x%02X failed on attempt %d/%d (%.2fs elapsed): %s",
                    cmd, attempt + 1, attempts, time.monotonic() - start, exc,
                )
                try:
                    self._ser.reset_output_buffer()
                except Exception:
                    pass
                if not reopened and self.port:
                    reopened = True
                    if self._try_reopen_port():
                        _log.info(
                            "write of command 0x%02X: reopened %s after the first failure, retrying",
                            cmd, self.port,
                        )
                    else:
                        _log.warning(
                            "write of command 0x%02X: could not reopen %s, retrying the existing handle",
                            cmd, self.port,
                        )
                if attempt < attempts - 1:
                    time.sleep(retry_delay)
                continue
        _log.error(
            "write of command 0x%02X gave up after %d attempts (%.2fs total): %s",
            cmd, attempts, time.monotonic() - start, last_exc,
        )
        # See point 2 above: mark the link dead now rather than letting
        # every subsequent command this session (cleanup included)
        # rediscover the exact same failure the slow way.
        self._close_port()
        raise CFA039xxTimeout(
            f"Write failure sending command 0x{cmd:02X} after {attempts} attempts "
            f"(pyserial/Windows write quirk - last error: {last_exc})"
        )

    def send_command(self, cmd: int, data: bytes = b"", timeout: float = 1.5) -> bytes:
        """Send a command and block for its success/error response.
        Raises CFA039xxError on an error response, CFA039xxTimeout if no
        response arrives in time."""
        if not self.is_connected():
            raise CFA039xxTimeout("Not connected to a module.")
        packet = build_packet(cmd, data)
        expect_ok = cmd | 0x40
        expect_err = cmd | 0xC0
        with self._send_lock:
            # drain any stale responses left from a previous timeout
            while not self._response_q.empty():
                self._response_q.get_nowait()
            self._write_with_retry(packet, cmd)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                remaining = max(0.0, deadline - time.monotonic())
                try:
                    ptype, rdata = self._response_q.get(timeout=min(0.1, remaining))
                except queue.Empty:
                    continue
                if ptype == expect_ok:
                    return rdata
                if ptype == expect_err:
                    err_code = rdata[-1] if rdata else 1
                    raise CFA039xxError(cmd, err_code)
                # Unrelated stray response (shouldn't normally happen since
                # we serialize commands) - ignore and keep waiting.
            raise CFA039xxTimeout(f"No response to command 0x{cmd:02X} within {timeout}s")

    def poll_reports(self) -> List[Tuple[int, bytes]]:
        """Non-blocking: drain and return all pending report packets."""
        out = []
        while True:
            try:
                out.append(self._report_q.get_nowait())
            except queue.Empty:
                break
        return out

    # -- module info / basics ------------------------------------------

    def ping(self, payload: bytes = b"ping") -> bytes:
        return self.send_command(CMD_PING, payload)

    def _read_module_info(self) -> ModuleInfo:
        data = self.send_command(CMD_MODULE_INFO, bytes([0]), timeout=1.0)
        version_string = data.decode("ascii", errors="ignore").strip("\x00")
        hw, fw = "", ""
        if ":" in version_string:
            try:
                hw, fw = version_string.split(":", 1)[1].split(",")
            except ValueError:
                pass
        return ModuleInfo(version_string=version_string, hardware=hw, firmware=fw)

    def clear_display(self):
        self.send_command(CMD_CLEAR_DISPLAY)

    # -- graphics core --------------------------------------------------

    def flush_display(self, timeout: float = 4.0):
        """Push all pending object changes to the physical screen at once
        (only meaningful because we enable manual display-update mode).

        Uses a longer response timeout than the 1.5s default (2026-08-17):
        this command can make the module redraw several objects at once,
        and real hardware has been seen to take noticeably longer than
        1.5s to get back an OK for it than a simple one-object command
        does."""
        self.send_command(CMD_GRAPHICS_CORE, bytes([GFX_MANUAL_UPDATE]), timeout=timeout)

    def set_background_color(self, rgb565: int):
        self.send_command(
            CMD_GRAPHICS_CORE,
            bytes([GFX_SET_BACKGROUND_COLOR, rgb565 & 0xFF, (rgb565 >> 8) & 0xFF]),
        )

    def set_default_font_slot(self, slot: int):
        self.send_command(CMD_GRAPHICS_CORE, bytes([STYLE_FONT_SLOT, 0, slot]))

    def set_default_font_size(self, size: int):
        size = max(1, min(255, int(size)))
        self.send_command(CMD_GRAPHICS_CORE, bytes([STYLE_FONT_SIZE, 0, size]))

    def set_object_text_color(self, obj_id: int, rgb565: int, timeout: float = 1.5):
        self.set_object_style_color(obj_id, STYLE_TEXT_A, rgb565, timeout=timeout)

    def set_object_style_color(
        self, obj_id: int, style_subcommand: int, rgb565: int, timeout: float = 1.5
    ):
        """Generic per-object (or default-style, if obj_id=0) color setter
        for any of the style color subcommands (19-30: Fill/Border/Control/
        Text, each in an A/B/C variant depending on the object type - see
        the command reference for what each maps to for a given object).

        Accepts an optional longer `timeout` - real hardware has been seen
        to respond slowly to the very first command sent right after a
        flush_display() that just committed several newly-created objects,
        presumably because the module is still busy redrawing (2026-08-17)."""
        self.send_command(
            CMD_GRAPHICS_CORE,
            bytes([style_subcommand, obj_id, rgb565 & 0xFF, (rgb565 >> 8) & 0xFF]),
            timeout=timeout,
        )

    def move_object(self, obj_id: int, x: int, y: int):
        x &= 0xFFFF
        y &= 0xFFFF
        self.send_command(
            CMD_GRAPHICS_CORE,
            bytes([GFX_MOVE_OBJECT, obj_id, x & 0xFF, (x >> 8) & 0xFF, y & 0xFF, (y >> 8) & 0xFF]),
        )

    def remove_object(self, obj_id: int):
        try:
            self.send_command(CMD_GRAPHICS_CORE, bytes([GFX_REMOVE_OBJECT, obj_id]))
        except CFA039xxError as exc:
            if exc.error_code != 32:  # "object id not in use" - already gone, fine
                raise

    # -- true-type text objects ------------------------------------------

    def measure_text(self, text: str) -> Tuple[int, int]:
        """Return (width_px, height_px) for `text` at the current default
        style, WITHOUT creating a real graphics object."""
        return self._text_object_command(
            TTF_NEW_TEXT_OBJECT, self.MEASURE_OBJECT_ID, text, option_extra_bit0=True
        )

    def new_text_object(
        self, obj_id: int, x: int, y: int, text: str, z: int = 1, center: bool = False
    ) -> Tuple[int, int]:
        opts = 0
        if center:
            opts |= 0x08
        data = bytearray([TTF_NEW_TEXT_OBJECT, obj_id, opts])
        data += (x & 0xFFFF).to_bytes(2, "little", signed=False)
        data += (y & 0xFFFF).to_bytes(2, "little", signed=False)
        data.append(z & 0xFF)
        data.append(0)  # touch reporting off (this model has no touchscreen)
        # Real hardware rejects a zero-length text payload with error 3
        # ("Invalid command length / options") - confirmed on an actual
        # CFA039A0-N-VDNT, though the software simulator used during
        # development didn't enforce this and let it through silently.
        # A single space renders as effectively blank and is always a
        # valid non-empty payload.
        data += (text or " ").encode("utf-8")
        resp = self.send_command(CMD_TRUE_TYPE_FONTS, bytes(data))
        return self._parse_text_size(resp)

    def modify_text_object(self, obj_id: int, text: str, center: bool = False) -> Tuple[int, int]:
        opts = 0
        if center:
            opts |= 0x08
        data = bytearray([TTF_MODIFY_TEXT_OBJECT, obj_id, opts])
        # See the identical note in new_text_object() - real hardware
        # rejects a zero-length text payload here too.
        data += (text or " ").encode("utf-8")
        resp = self.send_command(CMD_TRUE_TYPE_FONTS, bytes(data))
        return self._parse_text_size(resp)

    def _text_object_command(
        self, subcommand: int, obj_id: int, text: str, option_extra_bit0: bool = False
    ) -> Tuple[int, int]:
        opts = 0x01 if option_extra_bit0 else 0
        data = bytearray([subcommand, obj_id, opts])
        data += (0).to_bytes(2, "little")
        data += (0).to_bytes(2, "little")
        data.append(1)
        data.append(0)
        data += text.encode("utf-8")
        resp = self.send_command(CMD_TRUE_TYPE_FONTS, bytes(data))
        return self._parse_text_size(resp)

    @staticmethod
    def _parse_text_size(resp: bytes) -> Tuple[int, int]:
        # resp[0] = subcommand echo, resp[1-2] = width, resp[3-4] = height
        width = int.from_bytes(resp[1:3], "little", signed=True)
        height = int.from_bytes(resp[3:5], "little", signed=True)
        return width, height

    # -- keypad -----------------------------------------------------------

    def set_keypad_reporting(self, press_mask: int = 0x3F, release_mask: int = 0x00):
        self.send_command(CMD_KEYPAD_REPORTING, bytes([press_mask & 0xFF, release_mask & 0xFF]))

    # -- LED control --------------------------------------------------------

    def set_keypad_led_color(
        self, r: int, g: int, b: int, keypad_mask: int = KEYPAD_LED_ALL, status_led_mask: int = 0x00
    ):
        """Set the RGB color of one or more keypad LEDs (and/or the 4
        onboard status LEDs) via command 14. Any key/status LED NOT
        included in the bitmasks keeps its previous color untouched."""
        self.send_command(
            CMD_LED_CONTROL,
            bytes([status_led_mask & 0xFF, keypad_mask & 0xFF, r & 0xFF, g & 0xFF, b & 0xFF]),
        )

    # -- progress bar -------------------------------------------------------

    def new_progress_bar(
        self,
        obj_id: int,
        x: int,
        y: int,
        width: int,
        height: int,
        label: str,
        minimum: int = 0,
        maximum: int = 100,
        value: int = 0,
        percentage: bool = True,
        value_on_right: bool = True,
        z: int = 1,
    ):
        """Create a progress-bar graphics object - a self-contained
        labeled bar+value display (e.g. "CPU  45%"). Colors come from the
        current default style at creation time (see set_object_style_color
        with obj_id=0 to set the default style first); each bar's colors
        can be changed individually afterwards via set_object_style_color
        with that bar's own obj_id."""
        opts = 0
        if percentage:
            opts |= PROGRESS_BAR_OPT_PERCENTAGE
        opts |= PROGRESS_BAR_OPT_VALUE_RIGHT if value_on_right else PROGRESS_BAR_OPT_VALUE_LEFT

        data = bytearray([PROGRESS_BAR_NEW_OR_FLAGS, obj_id, opts])
        data += (x & 0xFFFF).to_bytes(2, "little")
        data += (y & 0xFFFF).to_bytes(2, "little")
        data += (width & 0xFFFF).to_bytes(2, "little")
        data += (height & 0xFFFF).to_bytes(2, "little")
        data.append(z & 0xFF)
        data.append(0)  # touch reporting off (no touchscreen on the -VDNT)
        data += (minimum & 0xFFFF).to_bytes(2, "little")
        data += (maximum & 0xFFFF).to_bytes(2, "little")
        data += (value & 0xFFFF).to_bytes(2, "little")
        data += label.encode("utf-8")
        self.send_command(CMD_PROGRESS_BAR, bytes(data))

    def set_progress_bar_value(self, obj_id: int, value: int):
        value = int(round(value))
        data = bytearray([PROGRESS_BAR_SET_OR_READ_VALUE, obj_id])
        data += (value & 0xFFFF).to_bytes(2, "little", signed=False)
        self.send_command(CMD_PROGRESS_BAR, bytes(data))
