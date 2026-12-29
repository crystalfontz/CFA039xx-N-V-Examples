"""Unit tests for sound_player.SoundPlayer, run against a real pygame
mixer using SDL's "dummy" audio driver (SDL_AUDIODRIVER=dummy) - this
still decodes and times the file for real, it just doesn't need an
actual sound card, which is why get_busy() timing checks below are
meaningful rather than fake. Generates its own tiny .wav and .mp3 test
tones with ffmpeg/wave so it needs no fixture files."""
import math
import os
import struct
import subprocess
import sys
import time
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from sound_player import SoundPlayer, SoundPlayerError, list_output_devices


def _make_wav(path: str, duration: float = 0.4, freq: float = 440.0):
    framerate = 44100
    n = int(framerate * duration)
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(framerate)
        frames = b"".join(
            struct.pack("<h", int(3000 * math.sin(2 * math.pi * freq * i / framerate))) for i in range(n)
        )
        w.writeframes(frames)


def main():
    wav_path = "/tmp/sfx_test_tone.wav"
    mp3_path = "/tmp/sfx_test_tone.mp3"
    _make_wav(wav_path, duration=0.4)
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=0.4",
                "-ar", "44100", "-ac", "1", "-b:a", "64k", mp3_path,
            ],
            check=True,
        )
        have_mp3 = True
    except Exception as exc:  # noqa: BLE001
        print(f"(skipping mp3 checks - ffmpeg unavailable: {exc})")
        have_mp3 = False

    player = SoundPlayer()

    assert player.is_busy() is False
    print("is_busy() is False before anything has ever played")

    player.play(wav_path)
    assert player.is_busy() is True
    print("is_busy() is True immediately after play() starts")

    t0 = time.monotonic()
    while player.is_busy():
        time.sleep(0.02)
    elapsed = time.monotonic() - t0
    assert 0.25 <= elapsed <= 1.0, f"expected the 0.4s wav to finish in roughly that time, took {elapsed:.2f}s"
    print(f"wav played to completion and is_busy() correctly went False after ~{elapsed:.2f}s")

    if have_mp3:
        player.play(mp3_path)
        assert player.is_busy() is True
        t0 = time.monotonic()
        while player.is_busy():
            time.sleep(0.02)
        elapsed = time.monotonic() - t0
        assert 0.25 <= elapsed <= 1.0, f"expected the 0.4s mp3 to finish in roughly that time, took {elapsed:.2f}s"
        print(f"mp3 played to completion too, after ~{elapsed:.2f}s")

    # stop() mid-playback should end it immediately, well before the
    # file's natural duration.
    player.play(wav_path)
    assert player.is_busy() is True
    time.sleep(0.05)
    player.stop()
    assert player.is_busy() is False
    print("stop() interrupts playback immediately")

    # A new play() call while something is already playing should take
    # over cleanly (no exception, no leftover "busy" from the old file).
    player.play(wav_path)
    time.sleep(0.05)
    player.play(wav_path)
    assert player.is_busy() is True
    player.stop()
    print("starting a new play() while one is already playing takes over cleanly")

    try:
        player.play("/tmp/definitely-does-not-exist.wav")
        raised = False
    except SoundPlayerError:
        raised = True
    assert raised, "expected playing a nonexistent file to raise SoundPlayerError"
    print("playing a missing file raises SoundPlayerError instead of crashing")

    player.shutdown()
    assert player.is_busy() is False
    print("shutdown() leaves the player in a clean, non-busy state")

    # --- output device selection (2026-08-18): lets sound effects be
    # routed to a virtual audio device (Voicemeeter/VB-Cable) instead of
    # the system default, so they reach a voice call without the user
    # switching their mic in Discord/Zoom/Teams each time. ---
    devices = list_output_devices()
    assert isinstance(devices, list)
    assert devices, "expected SDL's dummy driver to report at least one device"
    print("list_output_devices() sees at least one device under the dummy driver:", devices)

    player2 = SoundPlayer()
    assert player2.get_output_device() is None
    player2.set_output_device(devices[0])
    assert player2.get_output_device() == devices[0]
    player2.play(wav_path)
    assert player2.is_busy() is True
    player2.stop()
    print("explicitly selecting a named output device still plays normally:", devices[0])

    # Switching devices while something is playing should stop it first
    # (a device switch means tearing down and reinitializing the mixer -
    # an in-progress sound can't be moved mid-stream) rather than raising
    # or leaving it in a confused state.
    player2.play(wav_path)
    assert player2.is_busy() is True
    player2.set_output_device(None)
    assert player2.is_busy() is False
    assert player2.get_output_device() is None
    print("switching output devices mid-playback stops the current sound cleanly")

    try:
        player2.set_output_device("Definitely Not A Real Audio Device XYZ")
        raised = False
    except SoundPlayerError:
        raised = True
    assert raised, "expected selecting a nonexistent output device to raise SoundPlayerError"
    # ...and the player should still be usable afterward, against the
    # last device that actually worked, rather than left broken.
    assert player2.get_output_device() is None
    player2.play(wav_path)
    assert player2.is_busy() is True
    player2.stop()
    print("selecting a nonexistent output device raises SoundPlayerError "
          "instead of silently failing, and the player stays usable afterward")

    player2.shutdown()

    print("SOUND PLAYER UNIT TEST PASSED")


if __name__ == "__main__":
    main()
