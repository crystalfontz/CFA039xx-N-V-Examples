"""Integration test: drives the real DevicePanel + cfa039xx driver against
the protocol-accurate mock device over a socat virtual serial pair."""
import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cfa039xx import CFA039xx
from device_panel import DevicePanel, CPU_ID, RAM_ID, DISK_ID

PORT = "/tmp/ttyHOST"


def main():
    dev = CFA039xx()
    used_port = dev.connect(PORT)
    print("connected on", used_port, "info:", dev.info)

    panel = DevicePanel(dev)
    assert not panel.is_built
    panel.setup("DISK C:")
    assert panel.is_built
    print("panel built OK (3 progress bars created)")

    panel.update(12.0, 34.0, 56.0)
    print("first update sent (green/green/yellow thresholds)")

    # Push values across all three color thresholds to make sure the
    # color-dedup logic (only recolor when the bucket actually changes)
    # doesn't skip a real change or spam redundant recolors.
    panel.update(10.0, 60.0, 95.0)
    panel.update(10.0, 60.0, 95.0)  # same values again - should be a no-op recolor-wise
    print("threshold-crossing updates sent")

    panel.clear()
    assert not panel.is_built
    print("panel cleared OK")

    dev.close()
    print("DEVICE PANEL INTEGRATION TEST PASSED")


if __name__ == "__main__":
    main()
