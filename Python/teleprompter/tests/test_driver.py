import time

import sys, os; sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."));
from cfa039xx import CFA039xx, is_supported_module, rgb_to_565, crc16

PORT = "/tmp/ttyHOST"


def test_crc_matches_known_examples():
    # From official Arduino library CRCLookupTable + verified byte-for-byte.
    assert crc16(bytes([0, 0])) == 0x0F47
    print("CRC self-check OK")


def test_rgb_conversion():
    assert rgb_to_565(0xFF, 0xFD, 0x95) == 0xFFF2  # datasheet worked example
    print("RGB565 conversion OK")


def test_connect_and_commands():
    dev = CFA039xx()
    used_port = dev.connect(PORT)
    print("connected on", used_port, "info:", dev.info)
    assert dev.info is not None
    assert is_supported_module(dev.info.version_string)

    dev.set_default_font_size(28)
    w, h = dev.measure_text("Ag")
    print("measured Ag ->", w, h)
    assert h > 0

    w1, h1 = dev.new_text_object(1, 6, 10, "Hello ")
    print("new_text_object ->", w1, h1)
    assert w1 > 0

    w2, h2 = dev.modify_text_object(1, "World ")
    print("modify_text_object ->", w2, h2)

    dev.move_object(1, 50, 10)
    dev.set_object_text_color(1, rgb_to_565(255, 255, 0))
    dev.flush_display()

    dev.ping(b"SEND_TICK")  # deliberately triggers mock to also emit a report

    reports = []
    print("waiting for synthetic keypress report...")
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline and not reports:
        reports = dev.poll_reports()
        time.sleep(0.05)
    print("reports:", reports)
    assert reports, "expected a synthetic keypad report from the mock device"
    ptype, data = reports[0]
    assert ptype == 0x80
    assert data[0] == 5  # KEY_TICK_PRESSED

    # error path: bogus command number should raise CFA039xxError
    from cfa039xx import CFA039xxError
    try:
        dev.send_command(0x3D, b"")  # not implemented by mock -> error resp
        raised = False
    except CFA039xxError as exc:
        raised = True
        print("got expected error:", exc)
    assert raised

    dev.remove_object(1)
    dev.close()
    print("ALL DRIVER INTEGRATION CHECKS PASSED")


if __name__ == "__main__":
    test_crc_matches_known_examples()
    test_rgb_conversion()
    test_connect_and_commands()
