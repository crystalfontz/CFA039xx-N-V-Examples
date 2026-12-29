"""Regression test for the write-failure retry/conversion fix in
cfa039xx.py's _write_with_retry(), found on real hardware in two
different flavors, across two rounds of testing:

Round 1: pyserial on Windows can raise serial.SerialTimeoutException
("Write timeout") from a USB-CDC virtual COM port even with a generous
write_timeout set. Round 2, after the round-1 fix (which only caught
that narrower exception): a plain serial.SerialException wrapping a raw
Windows WriteFile failure (seen as "The device does not recognize the
command" / WinError 22, when the port's underlying handle glitches) -
and separately, 3 immediate back-to-back retries with no delay between
them all failing the same way in a real-hardware log, showing that an
instant retry alone isn't always enough.

Both exception flavors are known pyserial/Windows quirks with USB-CDC
ports - and before round 1, neither was caught anywhere, so either one
escaped uncaught past every `except (CFA039xxError, CFA039xxTimeout)`
in the app and crashed mid-command instead of being handled like any
other device error.

This test doesn't need a real or simulated serial port - it swaps in a
fake `_ser` stub that raises a chosen exception on demand, and drives
_write_with_retry() directly (with retry_delay=0 so the test itself
runs fast) to confirm: (1) a transient failure (either flavor) that
clears up within a few retries is invisible to the caller, (2) a
failure that never clears up (either flavor) is converted into the same
CFA039xxTimeout every caller already knows how to handle, instead of a
raw pyserial exception escaping the driver, and (3) reset_output_buffer()
is called between retries (best-effort, must never itself raise)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import serial

from cfa039xx import CFA039xx, CFA039xxTimeout


class _FlakyWriteStub:
    """Stands in for a pyserial Serial object: raises `exc_factory()` on
    its write() call `fail_count` times before finally succeeding. Also
    tracks reset_output_buffer() calls, matching the real Serial API
    method _write_with_retry() calls between retries."""

    def __init__(self, fail_count: int, exc_factory=lambda: serial.SerialTimeoutException("Write timeout")):
        self.fail_count = fail_count
        self.exc_factory = exc_factory
        self.calls = 0
        self.reset_output_buffer_calls = 0

    def write(self, packet: bytes):
        self.calls += 1
        if self.calls <= self.fail_count:
            raise self.exc_factory()
        return len(packet)

    def reset_output_buffer(self):
        self.reset_output_buffer_calls += 1


def _write_failed_error():
    # Mirrors the real-world error seen on Aaron's hardware: a plain
    # SerialException (not the SerialTimeoutException subclass) wrapping
    # a raw Windows WriteFile failure.
    return serial.SerialException(
        "WriteFile failed (PermissionError(13, 'The device does not recognize the command.', None, 22))"
    )


def main():
    dev = CFA039xx()

    for label, exc_factory in [
        ("SerialTimeoutException", lambda: serial.SerialTimeoutException("Write timeout")),
        ("plain SerialException (WriteFile failure)", _write_failed_error),
    ]:
        # Case 1: fails 3 times in a row (more than the old attempts=3
        # cap, which real hardware showed wasn't always enough), then
        # succeeds on the 4th attempt - should be totally invisible to
        # the caller, and reset_output_buffer() should have been tried
        # after each of the 3 failures.
        stub = _FlakyWriteStub(fail_count=3, exc_factory=exc_factory)
        dev._ser = stub
        dev._write_with_retry(b"\x00\x00\x00\x00", cmd=0, retry_delay=0)
        assert stub.calls == 4, stub.calls
        assert stub.reset_output_buffer_calls == 3, stub.reset_output_buffer_calls
        print(f"transient {label} (3 failures, then success) was retried through silently, "
              f"with reset_output_buffer() tried between each retry")

        # Case 2: never succeeds - should be converted to
        # CFA039xxTimeout, not a raw pyserial exception, after the full
        # attempts budget (15 by default, since 5 wasn't patient enough
        # on real hardware) is exhausted.
        stub2 = _FlakyWriteStub(fail_count=99, exc_factory=exc_factory)
        dev._ser = stub2
        try:
            dev._write_with_retry(b"\x00\x00\x00\x00", cmd=0x2B, retry_delay=0)
            raise AssertionError(f"expected a persistent {label} to raise CFA039xxTimeout")
        except CFA039xxTimeout as exc:
            assert "0x2B" in str(exc)
            assert stub2.calls == 15, stub2.calls
            print(f"persistent {label} converted to CFA039xxTimeout after {stub2.calls} attempts, "
                  f"not a raw pyserial exception -", exc)
        except serial.SerialException:
            raise AssertionError(f"a raw {label} escaped _write_with_retry() uncaught")

    # A broken reset_output_buffer() (e.g. a stub/real port that doesn't
    # support it) must never itself derail the retry - it's best-effort.
    class _NoResetStub(_FlakyWriteStub):
        def reset_output_buffer(self):
            raise AttributeError("no such method on this stub")

    stub3 = _NoResetStub(fail_count=1)
    dev._ser = stub3
    dev._write_with_retry(b"\x00\x00\x00\x00", cmd=0, retry_delay=0)
    print("a broken reset_output_buffer() doesn't prevent the retry from succeeding")

    print("WRITE RETRY REGRESSION TEST PASSED")


if __name__ == "__main__":
    main()
