"""Checks that auto-detect accepts every supported CFA039xx-N-V module and
skips anything else. Doesn't need a real or simulated serial port - the
driver's port handling is stubbed out."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cfa039xx import CFA039xx, CFA039xxTimeout, ModuleInfo, is_supported_module

A0 = "CFA039A0-N-VDxT:h1v4,f1v0"
B0 = "CFA039B0-N-VDxT:h1v0,f1v0"
OTHER = "CFA835:h1v1,f1v0"


def make_device(ports):
    """A driver whose serial ports are the {port: version string} given."""
    dev = CFA039xx()
    opened = []
    dev.list_candidate_ports = lambda: list(ports)
    dev._open_port = opened.append
    dev._close_port = lambda: None
    dev._read_module_info = lambda: ModuleInfo(ports[opened[-1]], "", "")
    dev._configure_after_connect = lambda: None
    return dev


def main():
    assert is_supported_module(A0)
    assert is_supported_module(B0)
    assert not is_supported_module(OTHER)
    assert not is_supported_module("")

    for version in (A0, B0):
        dev = make_device({"other": OTHER, "module": version})
        assert dev.connect() == "module"
        assert dev.info.version_string == version
        print("auto-detect found", version)

    try:
        make_device({"other": OTHER}).connect()
    except CFA039xxTimeout:
        print("auto-detect skipped", OTHER)
    else:
        raise AssertionError("auto-detect accepted an unsupported module")

    print("MODULE DETECTION TEST PASSED")


if __name__ == "__main__":
    main()
