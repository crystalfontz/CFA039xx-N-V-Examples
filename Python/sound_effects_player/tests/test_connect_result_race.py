"""Regression test for a real bug found on real hardware: with two
connect attempts in flight at once (the silent startup auto-detect, plus
a manual Connect click before it finished), the old implementation used
a single shared FIFO queue for both attempts' results. Whichever
attempt's polling loop happened to fire next would dequeue whatever was
at the head of the queue - even if it actually belonged to the OTHER
attempt. That could apply the wrong `is_auto` flag to a result, which
silently swallowed a real manual-click connection failure (no error
popup at all, just "Not connected") instead of showing it, exactly as
seen on real hardware: "pressed connect, it says connecting for a
second, then goes back to Not connected" with no error dialog.

The fix keys each attempt's result by its own generation number in a
dict instead of a shared queue, so no attempt's polling loop can ever
consume another attempt's result. This test drives that logic directly
(bypassing real worker threads/timing, which are inherently racy to
test deterministically) by manually populating results out of order and
confirming: each generation's own poll only ever sees its own result,
a stale generation's result is discarded without touching the UI, and a
manual (is_auto=False) failure on the CURRENT generation always shows
the error popup - it can never be misattributed to an unrelated auto
attempt's is_auto=True."""
import os
import sys
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from tray_app import SoundEffectsApp


def main():
    app = SoundEffectsApp()
    try:
        # Neutralize whatever the real startup auto-connect is doing in
        # the background - this test drives the result-handling logic
        # directly and doesn't need it to actually resolve.
        app._connect_generation = 0
        app._device_connect_results.clear()

        # --- Scenario 1: a stale (superseded) attempt's result must
        # never be applied to the UI, regardless of its own kind/is_auto,
        # and must not be visible to a DIFFERENT generation's poll call.
        app._connect_generation = 2
        app._device_connect_results[1] = ("error", "stale auto failure", None)
        app._device_connect_results[2] = ("error", "the real manual failure", None)

        with mock.patch("tray_app.messagebox.showerror") as mock_error:
            # Generation 1's own poll call (the stale auto attempt) must
            # only ever see ITS OWN entry (key 1), never generation 2's.
            app._poll_device_connect_result(my_generation=1, is_auto=True)
            assert 1 not in app._device_connect_results, "gen 1's poll should have consumed its own entry"
            assert 2 in app._device_connect_results, "gen 1's poll must not touch gen 2's entry"
            mock_error.assert_not_called()
        print("stale generation's own poll only ever consumed its own entry, not the newer one's")

        with mock.patch("tray_app.messagebox.showerror") as mock_error:
            # Generation 2's own poll call is the CURRENT generation and
            # a manual (is_auto=False) failure - this must show the
            # error popup with the real message, not be silently dropped.
            app._poll_device_connect_result(my_generation=2, is_auto=False)
            mock_error.assert_called_once()
            args, _ = mock_error.call_args
            assert "the real manual failure" in args[1], args
            assert app.device_status_var.get() == "Not connected"
        print("current generation's manual failure correctly showed the error popup")

        # --- Scenario 2: the reverse arrival order - the newer (manual)
        # result becomes available and is polled first, then the older
        # stale auto result arrives later and must be discarded silently
        # without clobbering the now-connected device.
        app._device_connect_results.clear()
        app.device = None
        app._connect_generation = 4
        fake_device = mock.MagicMock()
        fake_device.info = None
        app._device_connect_results[4] = ("ok", fake_device, "COM4")

        with mock.patch("tray_app.DeviceList") as mock_device_list_cls:
            mock_device_list_cls.return_value = mock.MagicMock()
            app._poll_device_connect_result(my_generation=4, is_auto=False)
        assert app.device is fake_device
        print("newer (manual) success applied correctly")

        app._device_connect_results[3] = ("ok", mock.MagicMock(), "COM4")
        with mock.patch("tray_app.messagebox.showerror") as mock_error:
            app._poll_device_connect_result(my_generation=3, is_auto=True)
            mock_error.assert_not_called()
        assert app.device is fake_device, "a late-arriving stale success must not replace the real connection"
        print("late-arriving stale success was discarded without disturbing the real connection")

        print("CONNECT RESULT RACE REGRESSION TEST PASSED")
    finally:
        app.icon.stop()
        app.root.destroy()


if __name__ == "__main__":
    main()
