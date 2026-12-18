"""Note names, MIDI numbers and frequencies (equal temperament, A4 = 440 Hz).

This module only uses the standard library, so it can be imported by every
tab, even when an audio-device package such as ``sounddevice`` is blocked.
"""

from __future__ import annotations

import math
import re

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
A4_MIDI = 69
A4_FREQUENCY = 440.0


def midi_to_name(midi: int) -> str:
    """60 -> 'C4', 69 -> 'A4', 21 -> 'A0'."""
    return f"{NOTE_NAMES[midi % 12]}{midi // 12 - 1}"


def name_to_midi(name: str) -> int:
    """'C4' -> 60, 'A#3' -> 58, 'Bb3' -> 58. Raises ValueError for invalid names."""
    match = re.fullmatch(r"\s*([A-Ga-g])([#b]?)(-?\d+)\s*", name)
    if not match:
        raise ValueError(f"Invalid note name: {name!r}")
    letter, accidental, octave = match.groups()
    midi = NOTE_NAMES.index(letter.upper()) + (int(octave) + 1) * 12
    if accidental == "#":
        midi += 1
    elif accidental == "b":
        midi -= 1
    if not 0 <= midi <= 127:
        raise ValueError(f"The note {name!r} is outside the MIDI range")
    return midi


def midi_to_frequency(midi: float) -> float:
    """Equal-tempered frequency in Hz: 69 -> 440.0, 60 -> 261.63."""
    return A4_FREQUENCY * 2.0 ** ((midi - A4_MIDI) / 12.0)


def parse_tone(text: str) -> float:
    """Return the frequency in Hz of a note name ('A4', 'Bb3') or a number ('440', '261.63 Hz').

    A decimal comma ('261,63') is accepted. Raises ValueError for anything else.
    """
    cleaned = text.strip()
    number = re.fullmatch(r"(\d+(?:[.,]\d*)?|[.,]\d+)\s*(?:hz)?", cleaned, flags=re.IGNORECASE)
    if number:
        frequency = float(number.group(1).replace(",", "."))
        if not math.isfinite(frequency) or frequency <= 0:
            raise ValueError("The frequency must be greater than 0 Hz.")
        return frequency
    try:
        return midi_to_frequency(name_to_midi(cleaned))
    except ValueError:
        raise ValueError(
            f"Could not read {text!r} as a tone. Write a note name such as A4 or Bb3, "
            "or a frequency such as 440 or 440 Hz."
        ) from None
