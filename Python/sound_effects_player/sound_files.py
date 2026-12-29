"""
sound_files.py

Scans a folder for .mp3/.wav sound-effect files. Kept separate from the
device/audio/Tkinter code so it's trivially unit-testable on its own.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List

SOUND_EXTENSIONS = (".mp3", ".wav")

DEFAULT_FOLDER = r"C:\sound-effects"


@dataclass
class SoundFile:
    display_name: str  # shown in the list - filename with extension
    path: str  # full path, used to actually play it


def scan_sound_files(folder: str) -> List[SoundFile]:
    """Every .mp3/.wav file directly inside `folder` (not subfolders),
    sorted case-insensitively by filename. Returns an empty list - rather
    than raising - if the folder doesn't exist or can't be read, so the
    UI can show a friendly "no files found" message instead of crashing
    (this matters especially on first run: C:\\sound-effects won't exist
    on most machines until the user creates it and drops files in)."""
    try:
        entries = os.listdir(folder)
    except OSError:
        return []

    files: List[SoundFile] = []
    for name in entries:
        full = os.path.join(folder, name)
        try:
            if not os.path.isfile(full):
                continue
        except OSError:
            continue
        if os.path.splitext(name)[1].lower() in SOUND_EXTENSIONS:
            files.append(SoundFile(display_name=name, path=full))

    files.sort(key=lambda f: f.display_name.lower())
    return files
