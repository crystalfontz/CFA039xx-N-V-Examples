"""
device_list.py

Renders a scrollable list of sound-effect filenames onto the CFA039xx-N-VDNT
physical display, one TrueType text object per visible row (command 0x2B),
with page-aligned windowing - moving the selection within the same page of
rows only updates colors/prefixes on the rows that actually changed; the
window only shifts (a full-page redraw) when the selection moves onto a
different page. This is the same fix used in the teleprompter project for
jank-free scrolling, applied here to a list instead of a word stream.

Uses the same cfa039xx.py driver as the other CFA039xx-N-VDNT apps in this
project (teleprompter, PC Stats Monitor).
"""

from __future__ import annotations

import logging
import time
from typing import Dict, List, Optional

from cfa039xx import CFA039xx, CFA039xxError, CFA039xxTimeout, DISPLAY_WIDTH, rgb_to_565

# Reuses the log file/handler tray_app.py sets up via logging.basicConfig()
# (that call configures the root logger, which every logger - including
# this one - propagates to by default, so no separate setup is needed
# here). Added while chasing a "connect succeeds, no error, but nothing
# shows on the module" report: this logs every command this module sends
# to build/update the on-device list, plus the width/height the module
# itself reports back for each text object, so the next capture of
# sound_effects_player.log will show concretely whether the module is
# actually receiving/rendering these commands or not.
log = logging.getLogger("sound_effects_player.device_list")

MARGIN_X = 10
MARGIN_TOP = 11  # was 6 - bumped +5px (2026-08-17): on real hardware the
# first row was rendering high enough to get visually clipped at the top
# of the screen. Every row uses this as its base y-offset, so this shifts
# the whole list down uniformly rather than special-casing row 0.
ROW_HEIGHT = 24
FONT_SIZE = 18
VISIBLE_ROWS = 5

# Reserve room for the "> " selection-cursor prefix on top of the actual
# measured text width, so a selected row's marker never gets clipped.
PREFIX_RESERVE_PX = 28

ROW_BASE_ID = 10  # object ids ROW_BASE_ID .. ROW_BASE_ID + VISIBLE_ROWS - 1

BG_COLOR = rgb_to_565(10, 10, 16)
TEXT_COLOR = rgb_to_565(190, 190, 200)  # normal, unselected row
HIGHLIGHT_COLOR = rgb_to_565(255, 255, 255)  # the cursor/selected row
PLAYING_COLOR = rgb_to_565(46, 204, 113)  # whichever row's sound is currently playing
EMPTY_COLOR = rgb_to_565(150, 150, 160)

NO_FILES_MESSAGE = "No .mp3/.wav files found"


class DeviceList:
    """Owns the VISIBLE_ROWS text objects used to show a scrollable file
    list on the module, and the pre-measured/truncated display strings for
    whatever file list was last loaded via set_files()."""

    def __init__(self, device: CFA039xx, visible_rows: int = VISIBLE_ROWS):
        self.device = device
        self.visible_rows = visible_rows
        self._built = False
        self._files: List[str] = []
        self._truncated: List[str] = []
        self._last_texts: Dict[int, str] = {}
        self._last_colors: Dict[int, int] = {}
        # Which row object ids have actually been created on the module
        # yet (see _set_row() below for why this matters - rows are no
        # longer pre-created here with placeholder text).
        self._created: set = set()

    @property
    def is_built(self) -> bool:
        return self._built

    def setup(self):
        d = self.device
        log.info("setup() starting: %d visible rows", self.visible_rows)
        d.set_default_font_size(FONT_SIZE)
        log.info("set_default_font_size(%d) ack'd", FONT_SIZE)
        # NOT calling set_background_color() here anymore (2026-08-17).
        # This was the one concrete, known code difference between this
        # renderer and the teleprompter's (confirmed working on real
        # hardware) - the teleprompter never sets an explicit background
        # color, relying on the module's boot-time default (already
        # black per its own README) instead. Flagged as a plausible lead
        # for the still-unexplained "every command succeeds, nothing
        # shows" symptom back when it was first noticed, but never
        # actually tested since the write-failure saga kept preempting a
        # clean log capture to test it against. Now that a fully clean
        # log (zero errors, every create/color acknowledged with
        # sensible width/height values) still showed nothing on the
        # module, this is worth actually eliminating as a variable.
        # BG_COLOR was already very close to black (10, 10, 16) so this
        # shouldn't be visually different anyway if it wasn't the cause.
        # Row objects themselves are no longer created here with a
        # placeholder - see _set_row_text() for why. Nothing else to do
        # until set_files()/show() have real content to give each row.
        self._built = True
        log.info("setup() done - rows will be created with their real text on first show()")

    def clear(self):
        if not self._built:
            return
        for i in range(self.visible_rows):
            try:
                self.device.remove_object(ROW_BASE_ID + i)
            except Exception:
                pass
        self._built = False
        self._files = []
        self._truncated = []
        self._created = set()
        self._last_texts = {}
        self._last_colors = {}

    def set_files(self, display_names: List[str]):
        """Call whenever the sound-effects folder's file list changes
        (initial load or a manual refresh). Measures + truncates every
        filename against the device's own font metrics *once* here, so
        scrolling afterward (show()) never needs another measure_text()
        round trip."""
        self._files = list(display_names)
        self._truncated = [self._truncate(name) for name in self._files]

    def show(self, selected_index: int, playing_index: Optional[int] = None):
        """Redraw the visible page of the list. `selected_index` is the
        cursor position (moved by the up/down keys); `playing_index`, if
        set, is highlighted green regardless of whether it's currently
        the cursor - so a sound started earlier keeps showing as playing
        even if the user has since scrolled the cursor elsewhere."""
        if not self._built:
            return

        n = len(self._files)
        if n == 0:
            self._show_message(NO_FILES_MESSAGE)
            return

        window_size = self.visible_rows
        window_start = (max(0, selected_index) // window_size) * window_size
        log.info(
            "show(selected=%d, playing=%r): %d files, window_start=%d",
            selected_index, playing_index, n, window_start,
        )

        # (obj_id, text, color), one entry per row that actually has a
        # file to show - see _remove_stale_rows() below for why a row
        # with no file for it is skipped entirely rather than sent as an
        # always-blank placeholder.
        rows = []
        active_ids = set()
        for i in range(window_size):
            obj_id = ROW_BASE_ID + i
            file_index = window_start + i
            if file_index >= n:
                continue
            active_ids.add(obj_id)
            is_selected = file_index == selected_index
            is_playing = playing_index is not None and file_index == playing_index
            prefix = "> " if is_selected else "  "
            text = prefix + self._truncated[file_index]
            if is_playing:
                color = PLAYING_COLOR
            elif is_selected:
                color = HIGHLIGHT_COLOR
            else:
                color = TEXT_COLOR
            rows.append((obj_id, text, color))

        self._remove_stale_rows(active_ids)
        self._apply_rows(rows)
        log.info("show() flush_display() done")

    def _show_message(self, message: str):
        self._remove_stale_rows({ROW_BASE_ID})
        self._apply_rows([(ROW_BASE_ID, message, EMPTY_COLOR)])

    def _remove_stale_rows(self, active_ids: set):
        """Remove any row object the module still has that isn't part of
        the page we're about to show (e.g. the file list got shorter, or
        we're switching to the "no files" message) - instead of sending
        it as an always-blank placeholder object.

        This also matters for real-hardware reliability (2026-08-17,
        round 11): the very first page build used to always create a
        full VISIBLE_ROWS worth of objects, several blank, no matter how
        few files there actually were. A real-hardware log showed that
        exact page build getting through the first 4 individually-
        flushed row creations cleanly (with content finally visible on
        the physical screen for the first time!) and then timing out on
        the 5th, identically on two separate fresh connections - with
        only 3 real files, 2 of those 5 rows were always going to be
        empty placeholders anyway. Not creating rows that have nothing
        to show cuts the amount of back-to-back command/flush traffic
        Connect has to push through in one go, which - whatever the
        exact underlying limit turns out to be - can only help."""
        stale = self._created - active_ids
        for obj_id in stale:
            try:
                self.device.remove_object(obj_id)
            except Exception:
                pass
            self._created.discard(obj_id)
            self._last_texts.pop(obj_id, None)
            self._last_colors.pop(obj_id, None)

    def _apply_rows(self, rows, _retry: bool = True):
        """Create/update text for every row in `rows`, flush if any row
        was newly created, then set colors for every row, then flush
        again.

        Two passes, not one, because of a real-hardware bug found
        2026-08-17: creating a text object and setting its style color
        (a *different* command family - 0x28 vs 0x2B) in the same
        uncommitted batch fails with `command 0x28 error 32: Object ID
        number not in use`, even though the object was just created
        successfully moments earlier in that same batch - the object
        apparently isn't visible to the 0x28 (Graphics Core / style)
        command family until a flush_display() actually commits it,
        even though later 0x2B (TrueType Fonts) calls on that same id
        work fine without a flush in between. Manual display-update mode
        is enabled specifically so a whole page of changes can be
        pushed to the screen atomically in one flush - this only adds a
        *second*, earlier flush on rows that were actually just created,
        so a row already on screen from a previous show() still only
        ever needs the one flush at the end, same as before.

        Also recovers from the *other* way error 32 has shown up on real
        hardware (2026-08-17): a row that was created and successfully
        recolored during an earlier show() call can, tens of seconds
        later, suddenly get "Object ID number not in use" from the
        device on a plain color change - nothing else about that row
        changed, and a real-hardware log showed a low-level write
        failure (see cfa039xx.py's _write_with_retry()) immediately
        beforehand on the very same command. That points at the module
        itself having actually reset/reconnected at that moment (wiping
        its whole onboard object table), not a bug in this app's
        bookkeeping - our `_created`/`_last_texts`/`_last_colors` still
        correctly reflect what *we* last sent, but the device's own
        memory of those objects is gone. Rather than surface that as a
        hard error and disconnect (which is all that used to happen),
        this now treats an error-32 response as a sign the on-device
        object table was reset, forgets everything we thought was
        already created, and rebuilds the entire current page from
        scratch exactly once - if that still fails, something else is
        wrong and it's raised normally.

        Two more real-hardware findings, both from 2026-08-17, changed
        how the *creation* pass itself works:

        First attempt (round 9): flushing all newly-created rows in one
        batch, then moving straight on to the color pass, made the very
        next command - the first set_object_text_color() - time out with
        "No response to command 0x28 within 1.5s", identically on two
        separate fresh connections. A settle delay plus a longer-timeout
        retry were added to compensate, on the theory that the module
        was just still busy redrawing after that one big flush.

        Round 10 showed that theory was too optimistic: even with a
        0.75s settle delay, the same call still got no response,
        and Aaron reported the physical screen visibly **flashing
        black** right around that point, immediately followed by the
        module dropping off Windows' device list entirely (the same
        "a device which does not exist was specified" error seen back
        in round 6). A black flash plus the module vanishing from the
        USB bus is a real reset, not a slow response - no timeout is
        long enough to wait out a device that's rebooting.

        The working theory now is that committing *several* newly
        created objects in a single flush is enough of a spike (in
        current draw and/or on-device processing) to brown out or
        otherwise crash a module that's already running close to its
        margins (consistent with round 6's marginal-power-or-cable
        evidence, which cfTest - which never does a 5-object batched
        create - would never have triggered). The fix here is to stop
        creating that spike in the first place: each newly-created row
        is now flushed **individually**, with a short pause afterward,
        instead of creating all of them and flushing once at the end.
        This spreads five small commits out instead of asking the
        module to redraw five objects at once - a much smaller ask each
        time. The color pass still batches normally (colors are cheap;
        this bug has only ever shown up around *creating* several new
        objects at once), but a retry-once-with-a-longer-timeout safety
        net is kept on every color call regardless, in case a stray
        delay still happens somewhere.

        This also recovers from a mid-batch module reset happening
        *between* two of these smaller per-row flushes: if a
        CFA039xxError/error 32 or CFA039xxTimeout escapes one of them,
        the outer except below still catches it and retries the whole
        page from scratch once, same as before."""
        d = self.device
        try:
            for obj_id, text, _color in rows:
                if self._set_row_text(obj_id, text):
                    # Flush (and settle) each newly-created row on its
                    # own - see the note above on why a single big batch
                    # flush for several new rows at once has been
                    # correlated with the module actually resetting.
                    d.flush_display()
                    time.sleep(0.2)
                    log.info(
                        "row %d: flushed individually right after creation, settled 0.2s",
                        obj_id,
                    )
            for obj_id, _text, color in rows:
                self._set_row_color(obj_id, color)
            d.flush_display()
        except (CFA039xxError, CFA039xxTimeout) as exc:
            is_object_table_reset = isinstance(exc, CFA039xxError) and exc.error_code == 32
            # A CFA039xxTimeout here (no response at all, mid-batch) is
            # treated the same as error 32: on real hardware both have
            # shown up around the module actually resetting (see the
            # round-9/round-10 notes above) rather than a plain protocol
            # rejection, so both are worth one from-scratch retry instead
            # of an immediate hard failure.
            if _retry and (is_object_table_reset or isinstance(exc, CFA039xxTimeout)):
                log.warning(
                    "device reported %s while building this page - the "
                    "module's on-device object table appears to have reset "
                    "(likely a transient USB dropout/module reset); "
                    "forgetting all tracked row objects and rebuilding this "
                    "page from scratch: %s",
                    "error 32 (object id not in use)" if is_object_table_reset else "a timeout",
                    exc,
                )
                self._created = set()
                self._last_texts = {}
                self._last_colors = {}
                self._apply_rows(rows, _retry=False)
            else:
                raise

    def _set_row_text(self, obj_id: int, text: str) -> bool:
        """Create or update a row's text. Returns True if this call
        created the object for the first time (obj_id wasn't already
        known) - see _apply_rows() for why the caller needs to know
        that."""
        d = self.device
        if obj_id not in self._created:
            # First real content for this row: create it directly with
            # its actual text via new_text_object(), instead of the
            # previous pattern of creating every row empty (well, a
            # single space) in setup() and then modify_text_object()-ing
            # it to the real text the first time show() runs.
            #
            # Real-hardware evidence (2026-08-17) points at that jump -
            # from a 1-character placeholder to a much longer real
            # string, via modify rather than create - as the likely
            # actual trigger for the write failures chased through
            # rounds 1-6: it has only ever happened on the very *first*
            # modify_text_object() call for a given object id, never on
            # a new_text_object() call (which has never failed, even
            # for the same-sized placeholder text); Crystalfontz's own
            # cfTest utility can draw real text on this exact module
            # without issue (ruling out a hardware/cable/power problem);
            # and the teleprompter, which calls modify_text_object()
            # constantly on this same driver, always creates each word
            # slot with its real text up front and never does an
            # empty-to-full jump the way this app's old setup() did - and
            # has never shown this symptom.
            y = MARGIN_TOP + (obj_id - ROW_BASE_ID) * ROW_HEIGHT
            w, h = d.new_text_object(obj_id, MARGIN_X, y, text)
            log.info(
                "row %d: new_text_object(x=%d, y=%d, text=%r) -> reported size (%d, %d) [first content]",
                obj_id, MARGIN_X, y, text, w, h,
            )
            self._created.add(obj_id)
            self._last_texts[obj_id] = text
            return True
        elif self._last_texts.get(obj_id) != text:
            w, h = d.modify_text_object(obj_id, text)
            log.info(
                "row %d: modify_text_object(text=%r) -> reported size (%d, %d)",
                obj_id, text, w, h,
            )
            self._last_texts[obj_id] = text
            return False
        else:
            log.debug("row %d: text unchanged (%r) - skipped", obj_id, text)
            return False

    def _set_row_color(self, obj_id: int, color: int):
        d = self.device
        if self._last_colors.get(obj_id) != color:
            try:
                d.set_object_text_color(obj_id, color)
            except CFA039xxTimeout as exc:
                # A bare timeout (no response at all) on a plain color
                # change is a smaller ask than the batched-create issue
                # _apply_rows() now avoids, but a stray one is still
                # possible - wait a moment and retry once with a longer
                # timeout before letting it become a full disconnect. If
                # the module has actually reset (not just slow), this
                # retry will fail fast anyway once the underlying write
                # layer notices the link is gone, and _apply_rows()'s own
                # from-scratch retry takes over from there.
                log.warning(
                    "row %d: set_object_text_color() timed out (%s) - "
                    "waiting and retrying once with a longer timeout",
                    obj_id, exc,
                )
                time.sleep(0.5)
                d.set_object_text_color(obj_id, color, timeout=3.0)
            log.info("row %d: set_object_text_color(0x%04X)", obj_id, color)
            self._last_colors[obj_id] = color
        else:
            log.debug("row %d: color unchanged (0x%04X or None) - skipped", obj_id, color if color is not None else 0)

    def _truncate(self, name: str) -> str:
        available = DISPLAY_WIDTH - 2 * MARGIN_X - PREFIX_RESERVE_PX
        try:
            width, _height = self.device.measure_text(name)
        except Exception:
            return name
        if width <= available:
            return name

        ellipsis = "..."
        lo, hi = 0, len(name)
        best = ellipsis
        while lo <= hi:
            mid = (lo + hi) // 2
            candidate = name[:mid] + ellipsis
            try:
                cwidth, _ = self.device.measure_text(candidate)
            except Exception:
                break
            if cwidth <= available:
                best = candidate
                lo = mid + 1
            else:
                hi = mid - 1
        return best
