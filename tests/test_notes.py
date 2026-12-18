"""Tests for core.notes (note names and tone parsing)."""

import unittest

from core import notes


class ParseToneTest(unittest.TestCase):
    def test_note_names(self):
        self.assertAlmostEqual(notes.parse_tone("A4"), 440.0)
        self.assertAlmostEqual(notes.parse_tone(" a4 "), 440.0)
        self.assertAlmostEqual(notes.parse_tone("C4"), 261.6255653, places=6)
        self.assertAlmostEqual(notes.parse_tone("A0"), 27.5)
        self.assertAlmostEqual(notes.parse_tone("Bb3"), notes.parse_tone("A#3"))
        self.assertAlmostEqual(notes.parse_tone("A#2"), 116.5409404, places=6)

    def test_frequencies(self):
        self.assertEqual(notes.parse_tone("440"), 440.0)
        self.assertEqual(notes.parse_tone("261.63 Hz"), 261.63)
        self.assertEqual(notes.parse_tone("261,63"), 261.63)
        self.assertEqual(notes.parse_tone("82.41hz"), 82.41)
        self.assertEqual(notes.parse_tone("440 HZ"), 440.0)

    def test_invalid(self):
        for text in ("", "H3", "A", "-5", "0", "0 Hz", "440 kHz", "A4 Hz", "abc"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                notes.parse_tone(text)

    def test_midi_helpers(self):
        self.assertEqual(notes.midi_to_name(69), "A4")
        self.assertEqual(notes.name_to_midi("C8"), 108)
        self.assertAlmostEqual(notes.midi_to_frequency(81), 880.0)


if __name__ == "__main__":
    unittest.main()
