"""Unit tests for sound_files.scan_sound_files - pure filesystem logic, no
device/audio/Tkinter involved."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from sound_files import scan_sound_files


def main():
    with tempfile.TemporaryDirectory() as tmp:
        # Mixed extensions, mixed case, a subfolder (should be ignored),
        # and a name that should sort after case-insensitive comparison.
        names = ["Explosion.wav", "beep.mp3", "Zap.WAV", "notes.txt", "readme.md"]
        for n in names:
            with open(os.path.join(tmp, n), "wb") as f:
                f.write(b"\x00")
        os.makedirs(os.path.join(tmp, "subfolder"))
        with open(os.path.join(tmp, "subfolder", "ignored.wav"), "wb") as f:
            f.write(b"\x00")

        results = scan_sound_files(tmp)
        display_names = [r.display_name for r in results]
        assert display_names == ["beep.mp3", "Explosion.wav", "Zap.WAV"], display_names
        print("case-insensitive sort + extension filtering + subfolder exclusion correct:", display_names)

        for r in results:
            assert os.path.isabs(r.path) or os.path.exists(r.path)
            assert os.path.dirname(r.path) == tmp
        print("paths point at the right files")

    # Nonexistent folder should return [] rather than raising.
    missing = scan_sound_files(os.path.join(tempfile.gettempdir(), "definitely-does-not-exist-12345"))
    assert missing == []
    print("missing folder returns an empty list instead of raising")

    print("SOUND FILES UNIT TEST PASSED")


if __name__ == "__main__":
    main()
