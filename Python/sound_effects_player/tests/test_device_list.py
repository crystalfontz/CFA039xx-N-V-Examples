"""Integration test: drives the real DeviceList + cfa039xx driver against
the protocol-accurate mock device over a socat virtual serial pair.
Verifies the page-aligned windowing (scrolling within a page only updates
colors, moving to a new page redraws it), the selected-vs-playing color
distinction, truncation, and the "no files" message."""
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from cfa039xx import CFA039xx, CFA039xxError, CFA039xxTimeout
from device_list import (
    DeviceList,
    ROW_BASE_ID,
    VISIBLE_ROWS,
    TEXT_COLOR,
    HIGHLIGHT_COLOR,
    PLAYING_COLOR,
    EMPTY_COLOR,
    NO_FILES_MESSAGE,
)

PORT = "/tmp/ttyHOST"


def main():
    dev = CFA039xx()
    dev.connect(PORT)
    print("connected on", dev.port, "info:", dev.info)

    dl = DeviceList(dev)
    assert not dl.is_built
    dl.setup()
    assert dl.is_built
    print("device list set up OK (rows are created lazily, with real content, on first show())")

    # 12 files - more than one page of VISIBLE_ROWS (5), so we can check
    # both within-page moves and page-shifting moves.
    files = [f"sound_{i:02d}.wav" for i in range(12)]
    dl.set_files(files)

    calls = []
    new_calls = []
    real_modify = dev.modify_text_object
    real_new = dev.new_text_object

    def recording_modify(obj_id, text, center=False):
        calls.append((obj_id, text))
        return real_modify(obj_id, text, center=center)

    def recording_new(obj_id, x, y, text, z=1, center=False):
        calls.append((obj_id, text))
        new_calls.append((obj_id, text))
        return real_new(obj_id, x, y, text, z=z, center=center)

    dev.modify_text_object = recording_modify
    dev.new_text_object = recording_new

    # --- initial render: page 0 (files 0-4), file 0 selected. Each row's
    # very first content should be created directly via new_text_object()
    # rather than modify_text_object()-ing a pre-existing placeholder -
    # see device_list.py's _set_row() for why this specific ordering
    # matters (2026-08-17, real-hardware write-failure investigation). ---
    dl.show(selected_index=0, playing_index=None)
    texts = {obj_id: text for obj_id, text in calls}
    assert texts[ROW_BASE_ID] == "> sound_00.wav", texts
    assert texts[ROW_BASE_ID + 1] == "  sound_01.wav", texts
    assert texts[ROW_BASE_ID + 4] == "  sound_04.wav", texts
    new_object_ids = {obj_id for obj_id, _ in new_calls}
    assert new_object_ids == {ROW_BASE_ID + i for i in range(VISIBLE_ROWS)}, (
        f"expected every row's first content to go through new_text_object(), got {new_object_ids}"
    )
    print("initial page renders files 0-4 with file 0 marked as selected, "
          "via new_text_object() since this is each row's first real content:", texts)

    # --- move selection within the same page (0 -> 2): only the two rows
    # whose prefix/color actually changed should get new modify_text_object
    # calls - not a full-page rewrite. ---
    calls.clear()
    dl.show(selected_index=2, playing_index=None)
    changed_objs = {obj_id for obj_id, _ in calls}
    assert changed_objs == {ROW_BASE_ID, ROW_BASE_ID + 2}, (
        f"expected only the old and new selected rows to redraw within the same page, got {changed_objs}"
    )
    print("moving the cursor within the same page only touches the 2 affected rows:", calls)

    # --- move to a different page (2 -> 6): should shift the window and
    # redraw every visible row with new content (files 5-9). ---
    calls.clear()
    dl.show(selected_index=6, playing_index=None)
    texts = {obj_id: text for obj_id, text in calls}
    assert texts[ROW_BASE_ID] == "  sound_05.wav", texts
    assert texts[ROW_BASE_ID + 1] == "> sound_06.wav", texts
    assert texts[ROW_BASE_ID + 4] == "  sound_09.wav", texts
    print("moving to a new page redraws the whole page with the new file range:", texts)

    # --- playing indicator: a row that's playing should be green even
    # when the cursor has moved elsewhere. ---
    color_calls = []
    real_color = dev.set_object_text_color

    def recording_color(obj_id, rgb565):
        color_calls.append((obj_id, rgb565))
        return real_color(obj_id, rgb565)

    dev.set_object_text_color = recording_color

    calls.clear()
    color_calls.clear()
    dl.show(selected_index=7, playing_index=5)  # cursor on file 7, but file 5 is playing
    color_map = dict(color_calls)
    assert color_map[ROW_BASE_ID] == PLAYING_COLOR, color_map  # file 5, row 0 on this page
    assert color_map[ROW_BASE_ID + 2] == HIGHLIGHT_COLOR, color_map  # file 7, cursor
    assert color_map[ROW_BASE_ID + 1] == TEXT_COLOR, color_map  # file 6, plain
    print("the playing row stays green even though the cursor moved elsewhere:", color_map)

    # --- empty list shows the friendly message, not a crash or stale rows ---
    calls.clear()
    dl.set_files([])
    dl.show(selected_index=0, playing_index=None)
    texts = {obj_id: text for obj_id, text in calls}
    assert texts[ROW_BASE_ID] == NO_FILES_MESSAGE, texts
    print("empty file list shows the 'no files' message:", texts[ROW_BASE_ID])

    # --- truncation: a filename far longer than the screen should get
    # shortened with an ellipsis rather than sent verbatim. ---
    long_name = "a_very_long_sound_effect_filename_that_will_not_fit_on_the_screen_at_all.wav"
    dl.set_files([long_name])
    calls.clear()
    dl.show(selected_index=0, playing_index=None)
    sent_text = dict(calls)[ROW_BASE_ID]
    assert sent_text.endswith("...")
    assert len(sent_text) < len(long_name)
    print("an overly long filename gets truncated with an ellipsis:", sent_text)

    # --- rows beyond the current file count aren't created at all: real
    # hardware (2026-08-17, round 11) showed the very first page build -
    # always exactly VISIBLE_ROWS objects, several blank whenever there
    # are fewer files than that - getting partway through a burst of 5
    # individual create+flush cycles (4 succeeded, content finally
    # appeared on the physical screen for the first time) and then
    # timing out on the 5th, identically on two separate fresh
    # connections. Only creating rows that actually have a file cuts
    # that burst down to the real file count instead of always padding
    # it out to a full page. ---
    dl5 = DeviceList(dev, visible_rows=5)
    dl5.setup()
    new_calls5 = []
    real_new5 = dev.new_text_object

    def recording_new5(obj_id, x, y, text, z=1, center=False):
        new_calls5.append(obj_id)
        return real_new5(obj_id, x, y, text, z=z, center=center)

    dev.new_text_object = recording_new5
    try:
        dl5.set_files(["a.wav", "b.wav", "c.wav"])
        dl5.show(selected_index=0, playing_index=None)
    finally:
        dev.new_text_object = real_new5
    assert set(new_calls5) == {ROW_BASE_ID, ROW_BASE_ID + 1, ROW_BASE_ID + 2}, (
        f"expected only 3 rows to be created for 3 files, got {new_calls5}"
    )
    print("only rows with an actual file get created - no blank filler rows for "
          "the unused part of the page:", new_calls5)

    # --- shrinking the file list removes the now-unused row objects
    # instead of leaving them as stale blank placeholders. ---
    remove_calls5 = []
    real_remove5 = dev.remove_object

    def recording_remove5(obj_id):
        remove_calls5.append(obj_id)
        return real_remove5(obj_id)

    dev.remove_object = recording_remove5
    try:
        dl5.set_files(["a.wav"])
        dl5.show(selected_index=0, playing_index=None)
    finally:
        dev.remove_object = real_remove5
    assert set(remove_calls5) == {ROW_BASE_ID + 1, ROW_BASE_ID + 2}, (
        f"expected the two now-unused rows to be removed, got {remove_calls5}"
    )
    assert dl5._created == {ROW_BASE_ID}, dl5._created
    dl5.clear()
    print("shrinking the file list removes the rows that no longer have a file:", remove_calls5)

    # --- object-table-reset recovery: real hardware (2026-08-17) showed
    # the device can respond "Object ID number not in use" (error 32) to
    # a plain color change on a row that was created and colored fine
    # moments earlier, apparently because the module itself reset and
    # wiped its onboard object table. DeviceList should recover by
    # forgetting its bookkeeping and rebuilding from scratch, not raise
    # and force a full disconnect. ---
    dl2 = DeviceList(dev, visible_rows=1)
    dl2.setup()
    real_color_for_reset_test = dev.set_object_text_color
    reset_state = {"raised": False}

    def flaky_color(obj_id, rgb565):
        if not reset_state["raised"]:
            reset_state["raised"] = True
            raise CFA039xxError(0x28, 32)
        return real_color_for_reset_test(obj_id, rgb565)

    dev.set_object_text_color = flaky_color
    try:
        dl2._apply_rows([(200, "recovery test row", TEXT_COLOR)])
    finally:
        dev.set_object_text_color = real_color_for_reset_test
    assert reset_state["raised"], "expected the simulated error 32 to fire once"
    assert 200 in dl2._created, "row should be recreated after recovering from the simulated reset"
    assert dl2._last_colors.get(200) == TEXT_COLOR, dl2._last_colors
    dl2.clear()
    print("an 'object id not in use' response mid-session is treated as a device-side "
          "reset and recovered from by rebuilding the row, instead of raising")

    # --- color-set timeout recovery: real hardware (2026-08-17) showed a
    # set_object_text_color() call can occasionally time out ("No
    # response to command 0x28 within 1.5s") even though nothing else is
    # wrong. DeviceList should wait a beat and retry that one call with a
    # longer timeout instead of blowing up the whole page. ---
    dl3 = DeviceList(dev, visible_rows=1)
    dl3.setup()
    real_color_for_timeout_test = dev.set_object_text_color
    timeout_state = {"raised": False, "retry_timeout": None}

    def flaky_color_timeout(obj_id, rgb565, timeout=1.5):
        if not timeout_state["raised"]:
            timeout_state["raised"] = True
            raise CFA039xxTimeout("No response to command 0x28 within 1.5s")
        timeout_state["retry_timeout"] = timeout
        return real_color_for_timeout_test(obj_id, rgb565)

    dev.set_object_text_color = flaky_color_timeout
    try:
        dl3._apply_rows([(201, "timeout retry test row", TEXT_COLOR)])
    finally:
        dev.set_object_text_color = real_color_for_timeout_test
    assert timeout_state["raised"], "expected the simulated timeout to fire once"
    assert timeout_state["retry_timeout"] == 3.0, (
        f"expected the retry to use a longer timeout, got {timeout_state['retry_timeout']!r}"
    )
    assert dl3._last_colors.get(201) == TEXT_COLOR, dl3._last_colors
    dl3.clear()
    print("a timeout on a color-set call is retried once with a longer timeout, "
          "instead of raising")

    # --- per-row flush during creation: real hardware (2026-08-17,
    # round 10) showed batching several newly-created rows into one big
    # flush_display() call was itself correlated with the module
    # resetting (a visible black flash on the physical screen, followed
    # by it dropping off the USB bus). Each newly-created row should now
    # get its own flush_display() call instead of one shared flush for
    # the whole batch. ---
    dl4 = DeviceList(dev, visible_rows=3)
    dl4.setup()
    flush_calls = {"count": 0}
    real_flush = dev.flush_display

    def counting_flush(timeout=4.0):
        flush_calls["count"] += 1
        return real_flush(timeout=timeout)

    dev.flush_display = counting_flush
    try:
        dl4._apply_rows([
            (210, "row a", TEXT_COLOR),
            (211, "row b", TEXT_COLOR),
            (212, "row c", TEXT_COLOR),
        ])
    finally:
        dev.flush_display = real_flush
    # One flush per newly-created row (3), plus the one final flush after
    # the color pass = 4 total - not a single shared flush for all three
    # creates.
    assert flush_calls["count"] == 4, (
        f"expected one flush per newly-created row plus a final flush, got {flush_calls['count']}"
    )
    dl4.clear()
    print("each newly-created row is flushed individually rather than batched into "
          "one shared flush:", flush_calls["count"], "flush_display() calls for 3 new rows")

    dl.clear()
    assert not dl.is_built
    print("device list cleared OK")

    dev.close()
    print("DEVICE LIST INTEGRATION TEST PASSED")


if __name__ == "__main__":
    main()
