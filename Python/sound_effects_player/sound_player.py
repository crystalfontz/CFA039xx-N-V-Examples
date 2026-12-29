"""
sound_player.py

Thin wrapper around pygame's mixer for playing one .mp3/.wav file at a
time through a chosen PC audio output. Kept in its own module so it's
unit-testable independently of the Tkinter/device code, and so a missing
or broken audio backend degrades gracefully (a friendly error) instead of
crashing the whole app.

pygame.mixer.music (rather than mixer.Sound) is used deliberately: it
streams the file instead of loading it fully into memory, handles both
mp3 and wav out of the box via bundled SDL_mixer, and starting a new
play() call implicitly replaces whatever was playing - which matches
exactly how the device's checkmark/tick button should behave (pick a new
one, it takes over).

Output device selection (2026-08-18): by default this plays through
Windows' normal default output device, same as before. But `SoundPlayer`
can also be pointed at a *specific* device by name - in particular, a
virtual audio device like a VB-Cable or a Voicemeeter virtual input -
so sound effects can be routed into a voice call (Discord/Zoom/Teams)
without the user needing to change their microphone/input there, or
their Windows default playback device, every time. This only works on
pygame builds with the SDL2-backed `pygame._sdl2.audio` submodule
(true for pygame-ce >= 2.x, which this project already requires) -
`list_output_devices()` returns an empty list gracefully on any build
that doesn't have it, and device selection is simply unavailable there.
"""

from __future__ import annotations

from typing import List, Optional

import pygame

try:
    from pygame._sdl2 import audio as _sdl2_audio
except Exception:  # pragma: no cover - only on a non-SDL2 pygame build
    _sdl2_audio = None


def list_output_devices() -> List[str]:
    """Return the names of every audio *playback* device SDL can currently
    see - normal ones like speakers/headphones, and any virtual audio
    device (VB-Cable, Voicemeeter's "VoiceMeeter Input"/"VoiceMeeter Aux
    Input", etc.) that's installed and running. Returns an empty list if
    this pygame build doesn't expose device enumeration at all (see the
    module docstring), NOT if there simply aren't any devices - so an
    empty list from a normal desktop usually means the feature isn't
    available here rather than "no audio hardware". Availability can
    change while the app is running (a virtual-cable app being closed,
    headphones unplugged), so call this fresh each time rather than
    caching the result.

    SDL can only enumerate devices once its audio subsystem is actually
    running (confirmed directly: `get_audio_device_names()` raises
    "Audio system not initialised" otherwise) - this matters because a
    caller (the tray app's UI) wants this list *before* anything has
    ever played, i.e. before any `SoundPlayer` has initialized the
    mixer at all. Rather than force every caller to know that ordering
    requirement, this starts the mixer with harmless default settings
    just long enough to enumerate if nothing has started it yet, then
    shuts it back down - leaving things exactly as uninitialized as they
    were before this call, so a `SoundPlayer` created against a specific
    saved device afterward still initializes against *that* device
    rather than finding the mixer already claimed by these defaults
    (pygame's mixer.init() is a no-op on parameters if the mixer is
    already initialized - it has to be quit() first to actually change
    anything)."""
    if _sdl2_audio is None:
        return []
    already_initialized = pygame.mixer.get_init() is not None
    try:
        if not already_initialized:
            pygame.mixer.init()
        return list(_sdl2_audio.get_audio_device_names(iscapture=False))
    except Exception:
        return []
    finally:
        if not already_initialized:
            try:
                pygame.mixer.quit()
            except Exception:
                pass


class SoundPlayerError(Exception):
    """Raised when the audio backend can't be initialized or a file can't
    be played (missing file, unsupported/corrupt format, no audio device
    available, the chosen output device no longer exists, etc.) - never
    raised for "nothing is playing"."""


class SoundPlayer:
    def __init__(self, device_name: Optional[str] = None):
        """`device_name`, if given, must be one of the strings
        `list_output_devices()` returns - playback goes to that specific
        device instead of the system default. Not validated until the
        mixer actually initializes (on the first play(), or immediately
        if set_output_device() is used instead)."""
        self._ready = False
        self._device_name = device_name

    def init(self):
        """Initialize the mixer against the currently-selected output
        device. Safe to call more than once - a no-op if already
        initialized."""
        if self._ready:
            return
        self._init_with_current_device()

    def _init_with_current_device(self):
        try:
            pygame.mixer.init(devicename=self._device_name)
            self._ready = True
        except Exception as exc:  # noqa: BLE001
            where = f" on '{self._device_name}'" if self._device_name else ""
            raise SoundPlayerError(f"Could not initialize audio output{where}: {exc}") from exc

    def set_output_device(self, device_name: Optional[str]):
        """Switch which audio device playback goes through (None = back
        to the system default). Stops whatever's currently playing (an
        in-progress sound can't be moved to a different device mid-
        playback) and re-initializes the mixer against the new device
        right away, so a bad/unavailable device choice raises
        SoundPlayerError immediately here - while the UI that triggered
        this change is still right there to show it - rather than
        silently failing the next time Play is pressed.

        If the new device fails to initialize, this rolls back to
        whichever device was in effect before the call (re-initializing
        it too) before raising, so a bad selection doesn't also leave
        playback broken for the device that *was* working."""
        if device_name == self._device_name:
            return
        previous_device_name = self._device_name
        self.stop()
        if self._ready:
            try:
                pygame.mixer.quit()
            except Exception:
                pass
            self._ready = False
        self._device_name = device_name
        try:
            self._init_with_current_device()
        except SoundPlayerError as exc:
            self._device_name = previous_device_name
            try:
                self._init_with_current_device()
            except SoundPlayerError:
                pass  # the previous device won't reinit either - leave not-ready
            raise exc

    def get_output_device(self) -> Optional[str]:
        return self._device_name

    def play(self, path: str):
        """Stop whatever's currently playing (if anything) and start this
        file from the beginning."""
        self.init()
        try:
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
        except Exception as exc:  # noqa: BLE001
            raise SoundPlayerError(f"Could not play '{path}': {exc}") from exc

    def stop(self):
        if not self._ready:
            return
        try:
            pygame.mixer.music.stop()
        except Exception:
            pass

    def is_busy(self) -> bool:
        if not self._ready:
            return False
        try:
            return bool(pygame.mixer.music.get_busy())
        except Exception:
            return False

    def shutdown(self):
        if not self._ready:
            return
        try:
            pygame.mixer.music.stop()
            pygame.mixer.quit()
        except Exception:
            pass
        self._ready = False
