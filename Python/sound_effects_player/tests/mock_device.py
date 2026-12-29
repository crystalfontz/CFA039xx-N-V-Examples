#!/usr/bin/env python3
"""A minimal simulator of the CFA039xx-N-VDxT packet protocol, used only to
integration-test cfa039xx.py against something that behaves like real
hardware, without needing the physical module attached."""
import sys
import time

import serial

import sys, os; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."));
from cfa039xx import build_packet, crc16, _PacketReassembler

PORT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/ttyDEV"
# Optional second argument: the version string to report, e.g. to act as a CFA039B0.
VERSION = sys.argv[2] if len(sys.argv) > 2 else "CFA039A0-N-VDxT:h1v4,f1v0"


def main():
    ser = serial.Serial(PORT, baudrate=115200, timeout=0.05)
    reasm = _PacketReassembler()
    print("mock device listening on", PORT, flush=True)
    while True:
        # See the matching comment in cfa039xx.py's _reader_loop: read(256)
        # blocks for the full timeout on every small packet instead of
        # returning as soon as data arrives. Doesn't matter for real
        # hardware (this is only the mock's own read of our outgoing
        # bytes), but it made every simulated round trip needlessly slow.
        first = ser.read(1)
        if not first:
            continue
        chunk = first + ser.read(ser.in_waiting)
        for ptype, data in reasm.feed(chunk):
            handle(ser, ptype, data)


def _report_packet(activity_code: int) -> bytes:
    ptype = 0x80  # keypad report
    data = bytes([activity_code])
    payload = bytes([ptype, len(data)]) + data
    crc = crc16(payload)
    return payload + bytes([crc & 0xFF, (crc >> 8) & 0xFF])


def handle(ser, cmd, data):
    print(f"mock device <- cmd=0x{cmd:02X} data={data!r}", flush=True)
    if cmd == 0x00:  # ping
        resp = data
        # Test-only hook: a real module obviously never interprets ping
        # payloads this way, but the mock does, so tests can simulate a
        # physical keypad button press without real hardware. Kept
        # backward compatible with the literal b"SEND_TICK" used by the
        # teleprompter/PC Stats Monitor test suites, plus a generic
        # b"SEND_KEY:<code>" form for any of the 12 press/release codes
        # (used here to simulate up/down/tick/cross for list navigation).
        if data == b"SEND_TICK":
            data_for_report = 5  # KEY_TICK_PRESSED
        elif data.startswith(b"SEND_KEY:") and len(data) > len(b"SEND_KEY:"):
            data_for_report = data[len(b"SEND_KEY:")]
        else:
            data_for_report = None

        if data_for_report is not None:
            ok_type = cmd | 0x40
            payload = bytes([ok_type, len(resp)]) + resp
            crc = crc16(payload)
            ser.write(payload + bytes([crc & 0xFF, (crc >> 8) & 0xFF]))
            ser.write(_report_packet(data_for_report))
            print(f"mock device: sent synthetic keypress report code={data_for_report}", flush=True)
            return
    elif cmd == 0x01:  # module info
        resp = VERSION.encode("ascii")
    elif cmd == 0x06:  # clear display
        resp = b""
    elif cmd == 0x17:  # keypad reporting
        resp = b""
    elif cmd == 0x21:  # interface options
        resp = b""
    elif cmd == 0x28:  # graphics core
        sub = data[0]
        if sub in (0, 1, 2, 10, 11, 12, 13):
            resp = bytes([sub])
        elif 15 <= sub <= 30:
            resp = bytes([sub])
        else:
            resp = bytes([sub])
    elif cmd == 0x2B:  # true type fonts
        sub = data[0]
        if sub == 2 or sub == 3:
            # fake width based on text length so we can sanity check layout math
            text = data[9:].decode("utf-8", errors="ignore") if sub == 2 else data[3:].decode("utf-8", errors="ignore")
            if not text:
                # Real hardware rejects a zero-length text payload for
                # New/Modify Text Object with error 3 ("Invalid command
                # length / options") - reproduce that here so this class
                # of bug is caught by the test suite instead of only
                # showing up on real hardware (see cfa039xx.py's
                # new_text_object()/modify_text_object() for the fix).
                err_type = cmd | 0xC0
                payload = bytes([err_type, 2, 1, 3])  # interface=1(usb), error=3
                crc = crc16(payload)
                ser.write(payload + bytes([crc & 0xFF, (crc >> 8) & 0xFF]))
                return
            width = len(text) * 14
            height = 30
            resp = bytes([sub]) + width.to_bytes(2, "little", signed=True) + height.to_bytes(2, "little", signed=True)
        else:
            resp = bytes([sub])
    elif cmd == 0x33:  # progress bar
        sub = data[0]
        resp = bytes([sub])
    elif cmd == 0x0E:  # LED control (keypad/status LED color)
        resp = b""
    else:
        # unknown command -> error response
        err_type = cmd | 0xC0
        payload = bytes([err_type, 2, 1, 1])  # interface=1(usb), error=1
        crc = crc16(payload)
        ser.write(payload + bytes([crc & 0xFF, (crc >> 8) & 0xFF]))
        return

    ok_type = cmd | 0x40
    payload = bytes([ok_type, len(resp)]) + resp
    crc = crc16(payload)
    ser.write(payload + bytes([crc & 0xFF, (crc >> 8) & 0xFF]))


if __name__ == "__main__":
    main()
