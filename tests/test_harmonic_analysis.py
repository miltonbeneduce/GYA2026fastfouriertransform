"""Tests for core.harmonic_analysis with synthetic signals whose answers are known.

Each test tone is a sum of sines with chosen levels (dB relative to the
fundamental) plus a little white noise. The noise is seeded, so every run
gives the same numbers.
"""

import math
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from core import harmonic_analysis as ha
from core.fft_processing import calculate_fft

# Levels in dB relative to H1. H9 is absent and H10 lies far below the noise.
LEVELS = {1: 0.0, 2: -6.0, 3: -10.0, 4: -15.0, 5: -20.0, 6: -25.0, 7: -30.0, 8: -40.0, 10: -110.0}


def tone(
    f0=440.0,
    levels=LEVELS,
    *,
    sample_rate=48000,
    seconds=1.5,
    shift_cents=None,
    frequencies=None,
    amplitude=0.3,
    noise=0.001,
    seed=0,
):
    """Sum of sines: harmonic n at n*f0 (shifted by shift_cents[n], or frequencies[n] if given)."""
    shift_cents = shift_cents or {}
    frequencies = frequencies or {}
    t = np.arange(int(seconds * sample_rate)) / sample_rate
    signal = np.zeros_like(t)
    for number, level in levels.items():
        frequency = frequencies.get(number, number * f0 * 2.0 ** (shift_cents.get(number, 0.0) / 1200.0))
        signal += amplitude * 10.0 ** (level / 20.0) * np.sin(2 * np.pi * frequency * t + 0.7 * number)
    return signal + noise * np.random.default_rng(seed).standard_normal(t.size)


def manual_profile(levels, *, f0=100.0, floor=-60.0, max_harmonics=6, nyquist=None):
    """A HarmonicProfile built by hand. levels maps n -> dB (None = not found); f_n = n * f0."""
    partials = []
    for number in range(2, max_harmonics + 1):
        centre = number * f0
        if nyquist is not None and centre >= nyquist:
            partials.append(ha.Partial(number=number, expected_hz=centre, analysable=False))
            continue
        level = levels.get(number)
        partials.append(ha.Partial(
            number=number,
            expected_hz=centre,
            analysable=True,
            found=level is not None,
            frequency_hz=centre if level is not None else None,
            level_db=level,
            cents=0.0 if level is not None else None,
            floor_db=floor,
        ))
    return ha.HarmonicProfile(
        label="manual", nominal_f0=f0, sample_rate=48000, settings=ha.HarmonicSettings(),
        f0_hz=f0, f0_cents=0.0, f0_above_floor_db=60.0, partials=tuple(partials),
        window_start_s=0.2, window_length_s=0.5,
    )


class AnalysisTest(unittest.TestCase):
    def test_known_levels_and_frequencies(self):
        profile = ha.analyze_harmonics(tone(), 48000, 440.0, ha.HarmonicSettings(max_harmonics=10))
        self.assertAlmostEqual(profile.f0_hz, 440.0, delta=440.0 * (2 ** (0.5 / 1200) - 1))
        self.assertAlmostEqual(profile.f0_cents, 0.0, delta=0.5)
        for number in range(2, 9):
            partial = profile.partial(number)
            with self.subTest(harmonic=number):
                self.assertTrue(partial.found)
                self.assertAlmostEqual(partial.level_db, LEVELS[number], delta=0.5)
                self.assertAlmostEqual(partial.cents, 0.0, delta=0.5)
                self.assertAlmostEqual(partial.frequency_hz, number * 440.0, delta=0.1)
        self.assertEqual(profile.warnings, ())
        self.assertAlmostEqual(profile.window_start_s, 0.2, delta=0.011)
        self.assertAlmostEqual(profile.window_length_s, 0.5)

    def test_harmonic_below_threshold_is_missing(self):
        profile = ha.analyze_harmonics(tone(), 48000, 440.0, ha.HarmonicSettings(max_harmonics=10))
        for number in (9, 10):
            partial = profile.partial(number)
            with self.subTest(harmonic=number):
                self.assertTrue(partial.analysable)
                self.assertFalse(partial.found)
                self.assertIsNone(partial.level_db)
                self.assertIsNone(partial.cents)
                self.assertIsNotNone(partial.floor_db)
                # The floor lies far below the fundamental but above the -110 dB harmonic.
                self.assertLess(partial.floor_db, -60.0)
                self.assertGreater(partial.floor_db, -110.0)
        self.assertEqual(profile.found_count, 7)

    def test_threshold_setting(self):
        # H8 is about 45 dB above the floor: found at a 40 dB threshold, missing at 50 dB.
        signal = tone()
        found = ha.analyze_harmonics(signal, 48000, 440.0, ha.HarmonicSettings(max_harmonics=8, threshold_db=40))
        missing = ha.analyze_harmonics(signal, 48000, 440.0, ha.HarmonicSettings(max_harmonics=8, threshold_db=50))
        self.assertTrue(found.partial(8).found)
        self.assertFalse(missing.partial(8).found)
        self.assertGreater(missing.partial(8).peak_above_floor_db, 40)
        self.assertEqual(found.partial(8).peak_above_floor_db, missing.partial(8).peak_above_floor_db)

    def test_shifted_harmonic(self):
        signal = tone(shift_cents={5: 15.0})
        profile = ha.analyze_harmonics(signal, 48000, 440.0, ha.HarmonicSettings(max_harmonics=8))
        self.assertAlmostEqual(profile.partial(5).cents, 15.0, delta=1.0)
        self.assertAlmostEqual(profile.partial(4).cents, 0.0, delta=0.5)
        self.assertAlmostEqual(profile.partial(5).level_db, -20.0, delta=0.5)

    def test_detuned_fundamental(self):
        # The whole tone 20 cents sharp: f0 deviates +20 cents, the harmonics 0 cents from n*f0.
        f0 = 440.0 * 2 ** (20 / 1200)
        profile = ha.analyze_harmonics(tone(f0), 48000, 440.0, ha.HarmonicSettings(max_harmonics=8))
        self.assertAlmostEqual(profile.f0_cents, 20.0, delta=0.5)
        self.assertAlmostEqual(profile.partial(6).cents, 0.0, delta=0.5)

    def test_piano_inharmonicity(self):
        # Stiff string: f_n = n F sqrt(1 + B n^2). The measured f0 is F sqrt(1 + B), so the
        # expected deviation of harmonic n from n * f0 is 1200 log2(sqrt((1 + B n^2) / (1 + B))).
        b, base = 4e-4, 220.0
        levels = {n: -3.0 * (n - 1) for n in range(1, 13)}
        frequencies = {n: n * base * math.sqrt(1 + b * n * n) for n in levels}
        signal = tone(levels=levels, frequencies=frequencies)
        profile = ha.analyze_harmonics(signal, 48000, 220.0, ha.HarmonicSettings(max_harmonics=12))
        for number in range(2, 13):
            expected = 1200 * math.log2(math.sqrt((1 + b * number**2) / (1 + b)))
            with self.subTest(harmonic=number):
                self.assertTrue(profile.partial(number).found)
                self.assertAlmostEqual(profile.partial(number).cents, expected, delta=1.0)

    def test_follow_inharmonicity(self):
        # B = 1e-3 pushes H8 and up more than 3 % away from n * f0. With fixed ranges they are
        # missed, or a range catches the partial below instead (H13's range holds the real H12).
        # Following the stretch finds every partial at its true frequency.
        b, base = 1e-3, 220.0
        levels = {n: -2.0 * (n - 1) for n in range(1, 16)}
        frequencies = {n: n * base * math.sqrt(1 + b * n * n) for n in levels}
        signal = tone(levels=levels, frequencies=frequencies)
        fixed = ha.analyze_harmonics(signal, 48000, 220.0, ha.HarmonicSettings())
        following = ha.analyze_harmonics(signal, 48000, 220.0, ha.HarmonicSettings(follow_inharmonicity=True))
        for number in range(8, 16):
            partial = fixed.partial(number)
            with self.subTest(fixed_harmonic=number):
                self.assertTrue(not partial.found or abs(partial.frequency_hz - frequencies[number]) > 5)
        self.assertAlmostEqual(fixed.partial(13).frequency_hz, frequencies[12], delta=0.5)
        for number in range(2, 16):
            expected = 1200 * math.log2(math.sqrt((1 + b * number**2) / (1 + b)))
            with self.subTest(harmonic=number):
                self.assertTrue(following.partial(number).found)
                self.assertAlmostEqual(following.partial(number).cents, expected, delta=1.0)
                self.assertAlmostEqual(following.partial(number).level_db, levels[number], delta=0.5)

    def test_attack_is_skipped(self):
        # 0.3 s of near-silence, then the tone. During its first 0.15 s a loud 1300 Hz
        # component (inside the search range of H3 = 1320 Hz) dies away.
        sample_rate = 48000
        silence = 0.001 * np.random.default_rng(5).standard_normal(int(0.3 * sample_rate))
        note = tone(seconds=1.2)
        t = np.arange(note.size) / sample_rate
        note += 0.9 * np.sin(2 * np.pi * 1300 * t) * np.clip(1 - t / 0.15, 0, None)
        signal = np.concatenate([silence, note])
        self.assertAlmostEqual(ha.find_onset(signal, sample_rate) / sample_rate, 0.3, delta=0.011)
        profile = ha.analyze_harmonics(signal, sample_rate, 440.0, ha.HarmonicSettings(max_harmonics=8))
        self.assertAlmostEqual(profile.window_start_s, 0.5, delta=0.011)
        self.assertAlmostEqual(profile.partial(3).frequency_hz, 1320.0, delta=0.2)
        self.assertAlmostEqual(profile.partial(3).level_db, -10.0, delta=0.5)

    def test_sample_rate_channels_and_volume(self):
        reference = ha.analyze_harmonics(tone(), 48000, 440.0, ha.HarmonicSettings(max_harmonics=8))
        with tempfile.TemporaryDirectory() as folder:
            mono_48k = Path(folder) / "mono_48k.flac"
            sf.write(mono_48k, tone(), 48000, subtype="PCM_24")
            stereo_44k = Path(folder) / "stereo_44k.wav"
            signal_44k = tone(sample_rate=44100, seed=1)
            sf.write(stereo_44k, np.column_stack([signal_44k, 0.5 * signal_44k]), 44100, subtype="FLOAT")
            quiet = Path(folder) / "quiet.wav"
            sf.write(quiet, 0.1 * tone(seed=2), 48000, subtype="FLOAT")
            profiles = [ha.analyze_file(path, 440.0, ha.HarmonicSettings(max_harmonics=8))
                        for path in (mono_48k, stereo_44k, quiet)]
        self.assertEqual(profiles[1].sample_rate, 44100)
        self.assertEqual(profiles[1].label, f"{Path(folder).name}/stereo_44k.wav")
        for profile in profiles:
            with self.subTest(file=profile.label):
                self.assertAlmostEqual(profile.f0_cents, reference.f0_cents, delta=0.2)
                for number in range(2, 9):
                    self.assertAlmostEqual(
                        profile.partial(number).level_db, reference.partial(number).level_db, delta=0.3
                    )

    def test_harmonics_above_nyquist(self):
        # At 8 kHz the Nyquist frequency is 4000 Hz: H10 (4400 Hz) and up cannot be measured.
        signal = tone(levels={1: 0.0, 2: -6.0}, sample_rate=8000)
        profile = ha.analyze_harmonics(signal, 8000, 440.0, ha.HarmonicSettings(max_harmonics=12))
        self.assertTrue(profile.partial(9).analysable)
        self.assertFalse(profile.partial(10).analysable)
        self.assertFalse(profile.partial(10).found)

    def test_fundamental_not_found(self):
        profile = ha.analyze_harmonics(tone(), 48000, 500.0)  # 440 Hz lies outside 500 Hz ± 3 %
        self.assertIsNone(profile.f0_hz)
        self.assertEqual(profile.partials, ())
        self.assertTrue(any("Fundamental not found" in warning for warning in profile.warnings))
        self.assertIsNone(profile.centroid_hz)
        self.assertEqual(ha.compare_profiles(profile, profile).harmonics_used, 0)

    def test_short_recording(self):
        profile = ha.analyze_harmonics(tone(seconds=0.5), 48000, 440.0, ha.HarmonicSettings(max_harmonics=4))
        self.assertAlmostEqual(profile.window_length_s, 0.3, delta=0.011)
        self.assertTrue(any("Short window" in warning for warning in profile.warnings))
        with self.assertRaises(ValueError):
            ha.analyze_harmonics(tone(seconds=0.25), 48000, 440.0)

    def test_clipping_warning(self):
        signal = np.clip(tone(amplitude=0.8), -1.0, 1.0)
        profile = ha.analyze_harmonics(signal, 48000, 440.0, ha.HarmonicSettings(max_harmonics=4))
        self.assertTrue(any("clipping" in warning for warning in profile.warnings))

    def test_invalid_settings(self):
        for settings in (
            ha.HarmonicSettings(max_harmonics=0),
            ha.HarmonicSettings(threshold_db=-1),
            ha.HarmonicSettings(tolerance=0),
            ha.HarmonicSettings(window_s=0.01),
            ha.HarmonicSettings(zero_padding=0),
        ):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                ha.analyze_harmonics(tone(), 48000, 440.0, settings)


class PeakAndFloorTest(unittest.TestCase):
    def test_parabolic_interpolation_finds_vertex(self):
        frequencies = np.arange(0.0, 100.0, 1.0)
        levels = -0.5 * (frequencies - 42.3) ** 2  # A parabola: interpolation is exact
        frequency, level = ha.find_peak(frequencies, levels, 30.0, 60.0)
        self.assertAlmostEqual(frequency, 42.3)
        self.assertAlmostEqual(level, 0.0)

    def test_flank_without_maximum_is_not_a_peak(self):
        frequencies = np.arange(0.0, 100.0, 1.0)
        levels = -np.abs(frequencies - 70.0)  # Peak at 70 Hz, outside the range
        self.assertIsNone(ha.find_peak(frequencies, levels, 40.0, 60.0))

    def test_side_lobe_is_not_a_peak(self):
        # A strong sine just above the range: its first side lobe (about 2.4 bins away) falls
        # inside the range. It is a local maximum, but the main lobe next to it is higher.
        sample_rate, length = 48000, 24000  # 2 Hz bins
        signal = np.sin(2 * np.pi * 1010.0 * np.arange(length) / sample_rate)
        spectrum = calculate_fft(signal, sample_rate, max_frequency=24000, zero_padding=8)
        arguments = (spectrum.frequencies, spectrum.amplitude_db, 990.0, 1007.0)
        self.assertIsNotNone(ha.find_peak(*arguments))
        self.assertIsNone(ha.find_peak(*arguments, dominance_hz=6.0))
        # The sine itself is still found when it lies inside the range.
        frequency, level = ha.find_peak(spectrum.frequencies, spectrum.amplitude_db, 990.0, 1030.0, dominance_hz=6.0)
        self.assertAlmostEqual(frequency, 1010.0, delta=0.01)
        self.assertAlmostEqual(level, 0.0, delta=0.05)

    def test_floor_of_white_noise(self):
        # For white noise the floor estimate equals the mean noise power.
        rng = np.random.default_rng(3)
        power = rng.exponential(2.0, size=20000)
        frequencies = np.arange(power.size, dtype=float)
        floor = ha.local_noise_floor(frequencies, 10 * np.log10(power), 10000.0, 10000.0, [])
        self.assertAlmostEqual(floor, 10 * math.log10(2.0), delta=0.1)


class MeasureTest(unittest.TestCase):
    def test_centroid_and_odd_even_by_hand(self):
        # f0 = 100 Hz, H2 amplitude 0.5, H3 amplitude 0.25, H4 missing.
        profile = manual_profile({2: 20 * math.log10(0.5), 3: 20 * math.log10(0.25)})
        expected = (100 * 1 + 200 * 0.5 + 300 * 0.25) / (1 + 0.5 + 0.25)
        self.assertAlmostEqual(profile.centroid_hz, expected)
        self.assertAlmostEqual(profile.centroid_ratio, expected / 100)
        self.assertAlmostEqual(profile.odd_even_db, 10 * math.log10(0.25**2 / 0.5**2))
        self.assertEqual(profile.found_count, 2)
        # Only even harmonics: no ratio.
        self.assertIsNone(manual_profile({2: -6.0, 4: -12.0}).odd_even_db)

    def test_measures_from_synthetic_tone(self):
        profile = ha.analyze_harmonics(tone(), 48000, 440.0, ha.HarmonicSettings(max_harmonics=8))
        amplitudes = {n: 10 ** (LEVELS[n] / 20) for n in range(1, 9)}
        centroid = sum(n * 440 * a for n, a in amplitudes.items()) / sum(amplitudes.values())
        odd = sum(amplitudes[n] ** 2 for n in (3, 5, 7))
        even = sum(amplitudes[n] ** 2 for n in (2, 4, 6, 8))
        self.assertAlmostEqual(profile.centroid_hz, centroid, delta=1.0)
        self.assertAlmostEqual(profile.odd_even_db, 10 * math.log10(odd / even), delta=0.2)


class CompareTest(unittest.TestCase):
    def test_identical_profiles(self):
        profile = manual_profile({2: -6.0, 3: -12.0, 4: -20.0})
        result = ha.compare_profiles(profile, profile)
        self.assertAlmostEqual(result.similarity, 1.0)
        self.assertAlmostEqual(result.mean_abs_db, 0.0)
        self.assertEqual(result.harmonics_used, 3)

    def test_known_values(self):
        first = manual_profile({2: -6.0, 3: -12.0})
        second = manual_profile({2: -12.0, 3: -6.0})
        a = np.array([10 ** (-6 / 20), 10 ** (-12 / 20)])
        b = a[::-1]
        result = ha.compare_profiles(first, second)
        self.assertAlmostEqual(result.similarity, float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b))))
        self.assertAlmostEqual(result.mean_abs_db, 6.0)
        self.assertEqual(result.harmonics_used, 2)

    def test_missing_harmonics(self):
        # H4: found in the first only -> the second file's floor (-50 dB) is used.
        # H5: missing in both -> left out. H6: found in both.
        first = manual_profile({2: -6.0, 4: -20.0, 6: -30.0}, floor=-55.0)
        second = manual_profile({2: -6.0, 6: -30.0}, floor=-50.0)
        result = ha.compare_profiles(first, second)
        self.assertEqual(result.harmonics_used, 3)  # H2, H4, H6
        self.assertAlmostEqual(result.mean_abs_db, (0 + 30 + 0) / 3)
        a = 10 ** (np.array([-6.0, -20.0, -30.0]) / 20)
        b = 10 ** (np.array([-6.0, -50.0, -30.0]) / 20)
        self.assertAlmostEqual(result.similarity, float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b))))

    def test_above_nyquist_is_left_out(self):
        first = manual_profile({2: -6.0, 3: -10.0, 5: -20.0})
        second = manual_profile({2: -6.0, 3: -10.0}, nyquist=450.0)  # H5 = 500 Hz cannot be measured
        self.assertEqual(ha.compare_profiles(first, second).harmonics_used, 2)

    def test_matrix(self):
        profiles = [
            manual_profile({2: -6.0, 3: -12.0}),
            manual_profile({2: -12.0, 3: -6.0}),
            manual_profile({2: -3.0, 3: -20.0, 4: -25.0}),
        ]
        matrix = ha.similarity_matrix(profiles)
        self.assertEqual(len(matrix), 3)
        for row in range(3):
            self.assertAlmostEqual(matrix[row][row].similarity, 1.0)
            for column in range(3):
                self.assertEqual(matrix[row][column], matrix[column][row])
                self.assertEqual(matrix[row][column], ha.compare_profiles(profiles[row], profiles[column]))


class CalculateFftTest(unittest.TestCase):
    def test_default_matches_original_formula(self):
        # The formula calculate_fft used before zero padding was added.
        signal = np.random.default_rng(4).standard_normal(10007)
        window = np.hanning(signal.size)
        amplitude = np.abs(np.fft.rfft(signal * window)) / np.sum(window)
        amplitude[1:-1] *= 2.0
        frequencies = np.fft.rfftfreq(signal.size, d=1 / 44100)
        visible = frequencies <= 5000
        expected = 20 * np.log10(np.maximum(amplitude, 1e-12))
        expected -= np.max(expected[visible])
        result = calculate_fft(signal, 44100)
        np.testing.assert_array_equal(result.frequencies, frequencies[visible])
        np.testing.assert_array_equal(result.amplitude_db, expected[visible])

    def test_zero_padding_refines_grid(self):
        signal = np.sin(2 * np.pi * 1000 * np.arange(4800) / 48000)
        plain = calculate_fft(signal, 48000)
        padded = calculate_fft(signal, 48000, zero_padding=4)
        self.assertAlmostEqual(plain.frequencies[1] / padded.frequencies[1], 4.0)
        self.assertEqual(padded.sample_count, 4800)
        self.assertAlmostEqual(padded.frequencies[np.argmax(padded.amplitude_db)], 1000.0)
        with self.assertRaises(ValueError):
            calculate_fft(signal, 48000, zero_padding=0)


if __name__ == "__main__":
    unittest.main()
