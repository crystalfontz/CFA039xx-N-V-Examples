"""Regression test for a real bug found on real hardware: creating or
modifying a TrueType text object (command 0x2B) with an empty string
sends a zero-length text payload, which real hardware rejects with
error 3 ("Invalid command length / options") - even though the software
simulator used during development let it through silently, which is why
this wasn't caught until Aaron's actual CFA039A0-N-VDNT logged it
(device_list.py's setup() creates each row with an empty string
initially). Fixed in cfa039xx.py's new_text_object()/modify_text_object()
by substituting a single space for an empty string before it's ever put
on the wire, since a lone space renders as effectively blank.

This test drives the real driver against the mock device (which was
also updated to enforce the same zero-length-text rejection real
hardware does, so a regression here would be caught automatically by
the rest of the test suite too, not just this file) and confirms:
(1) an empty string never crashes new_text_object()/modify_text_object(),
and (2) the mock's validation is real, not a no-op, by constructing a
raw zero-length-text packet that bypasses the driver's fix entirely and
confirming the mock does reject it with error 3."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cfa039xx import CFA039xx, CFA039xxError, TTF_NEW_TEXT_OBJECT, TTF_MODIFY_TEXT_OBJECT, CMD_TRUE_TYPE_FONTS

PORT = "/tmp/ttyHOST"


def main():
    dev = CFA039xx()
    dev.connect(PORT)
    print("connected on", dev.port)

    # (1) The fixed driver methods must never send a truly empty text
    # payload, so an empty string must not raise.
    dev.new_text_object(50, 0, 0, "")
    print("new_text_object('') did not raise - real hardware would have rejected a literal empty payload")

    dev.modify_text_object(50, "")
    print("modify_text_object('') did not raise either")

    dev.new_text_object(51, 0, 20, " ")
    dev.modify_text_object(51, "already non-empty")
    print("non-empty text still works normally")

    # (2) Prove the mock's rejection is real (not a no-op) by sending a
    # genuinely zero-length text payload directly, bypassing the fixed
    # driver methods entirely.
    raw_data = bytes([TTF_NEW_TEXT_OBJECT, 52, 0]) + (0).to_bytes(2, "little") + (0).to_bytes(2, "little") + bytes([1, 0])
    try:
        dev.send_command(CMD_TRUE_TYPE_FONTS, raw_data)
        raise AssertionError("expected a raw zero-length text payload to be rejected by the mock")
    except CFA039xxError as exc:
        assert exc.error_code == 3, exc
        print("confirmed: a genuinely empty text payload is rejected by the mock with error 3, exactly like real hardware -", exc)

    dev.close()
    print("EMPTY TEXT OBJECT FIX REGRESSION TEST PASSED")


if __name__ == "__main__":
    main()
