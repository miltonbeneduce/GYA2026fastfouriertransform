"""Numerical comparison of harmonic peaks between recordings of the same tone.

For every recording the analysis

1. finds the attack and takes a fixed window from the steady part after it,
2. calculates a Hann-windowed, zero-padded spectrum with ``calculate_fft``,
3. finds the fundamental near the given frequency and every harmonic near
   n * (measured fundamental), refined with parabolic interpolation,
4. accepts a peak only when it is far enough above the local noise floor.

Harmonics are numbered as partials: H1 is the fundamental, H2 the first
overtone, and so on. Levels are given in dB relative to H1, so the recording
volume does not matter. Nothing here imports Qt, so every function can be
tested on its own (see tests/test_harmonic_analysis.py).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from pathlib import Path

import numpy as np

from core.audio_io import load_audio
from core.fft_processing import calculate_fft

MIN_WINDOW_SECONDS = 0.10   # Shorter steady parts are rejected
CLIP_LEVEL = 0.999          # |sample| at or above this counts as clipping
FLOOR_EXCLUSION_BINS = 3    # Bins (of the unpadded FFT) on each side of a peak left out of the floor
MEDIAN_TO_MEAN_NOISE_DB = 10.0 * math.log10(1.0 / math.log(2.0))  # 1.59 dB, see local_noise_floor


@dataclass(frozen=True)
class HarmonicSettings:
    """User-adjustable analysis parameters (the GUI shows each of them)."""

    max_harmonics: int = 15          # Highest harmonic number analysed (H1 = fundamental)
    threshold_db: float = 10.0       # A peak must be this far above the local noise floor
    tolerance: float = 0.03          # Search range: expected frequency ± 3 %
    skip_attack_s: float = 0.20      # Time skipped after the attack
    window_s: float = 0.50           # Length of the analysed window
    zero_padding: int = 8            # FFT length = zero_padding * window length
    follow_inharmonicity: bool = False  # Move the search centre with stretched partials (piano)
    onset_range_db: float = 30.0     # Attack = first 10 ms block within this range of the loudest

    def validate(self) -> None:
        if not 1 <= int(self.max_harmonics) <= 100:
            raise ValueError("The number of harmonics must be between 1 and 100.")
        if self.threshold_db < 0:
            raise ValueError("The threshold must be at least 0 dB.")
        if not 0 < self.tolerance <= 0.5:
            raise ValueError("The search range must be between 0 and 50 %.")
        if self.skip_attack_s < 0:
            raise ValueError("The skipped attack time cannot be negative.")
        if self.window_s < MIN_WINDOW_SECONDS:
            raise ValueError(f"The window must be at least {MIN_WINDOW_SECONDS:.2f} s long.")
        if int(self.zero_padding) != self.zero_padding or self.zero_padding < 1:
            raise ValueError("Zero padding must be a whole number of at least 1.")


@dataclass(frozen=True)
class Partial:
    """One harmonic (n >= 2). Levels are in dB relative to the fundamental."""

    number: int
    expected_hz: float                 # Centre of the search range
    analysable: bool                   # False when the harmonic lies above the Nyquist frequency
    found: bool = False
    frequency_hz: float | None = None  # Measured peak frequency (None when not found)
    level_db: float | None = None      # Peak level relative to H1 (None when not found)
    cents: float | None = None         # Deviation from exactly n * f0 (None when not found)
    floor_db: float | None = None      # Local noise floor relative to H1
    peak_above_floor_db: float | None = None  # Highest peak in the range minus the floor, found or not

    @property
    def amplitude(self) -> float | None:
        """Linear amplitude relative to the fundamental (H1 = 1)."""
        return None if self.level_db is None else 10.0 ** (self.level_db / 20.0)


@dataclass(frozen=True)
class HarmonicProfile:
    """Analysis result for one recording."""

    label: str
    nominal_f0: float
    sample_rate: int
    settings: HarmonicSettings
    f0_hz: float | None                 # Measured fundamental (None when not found)
    f0_cents: float | None              # Deviation of f0_hz from nominal_f0
    f0_above_floor_db: float | None
    partials: tuple[Partial, ...]       # H2 ... H<max_harmonics>
    window_start_s: float
    window_length_s: float
    warnings: tuple[str, ...] = ()

    @property
    def found_count(self) -> int:
        """Number of overtones (H2 and up) found above the threshold."""
        return sum(partial.found for partial in self.partials)

    @property
    def centroid_hz(self) -> float | None:
        return spectral_centroid(self)

    @property
    def centroid_ratio(self) -> float | None:
        centroid = spectral_centroid(self)
        return None if centroid is None or not self.f0_hz else centroid / self.f0_hz

    @property
    def odd_even_db(self) -> float | None:
        return odd_even_ratio_db(self)

    def partial(self, number: int) -> Partial | None:
        for partial in self.partials:
            if partial.number == number:
                return partial
        return None


@dataclass(frozen=True)
class ProfileComparison:
    """How alike two harmonic profiles are."""

    similarity: float | None     # Cosine similarity 0...1 (None when nothing could be compared)
    mean_abs_db: float | None    # Mean |level difference| in dB per compared harmonic
    harmonics_used: int          # Number of harmonics that entered the comparison


# --------------------------------------------------------------------------- helpers

def cents(frequency: float, reference: float) -> float:
    """Distance in cents from reference to frequency (100 cents = one semitone)."""
    return 1200.0 * math.log2(frequency / reference)


def find_onset(signal: np.ndarray, sample_rate: int, *, range_db: float = 30.0, block_s: float = 0.010) -> int:
    """Sample index of the attack: the first 10 ms block within ``range_db`` of the loudest block."""
    samples = np.asarray(signal, dtype=np.float64)
    block = max(1, int(round(sample_rate * block_s)))
    block_count = int(np.ceil(samples.size / block))
    padded = np.zeros(block_count * block)
    padded[: samples.size] = samples
    rms = np.sqrt(np.mean(padded.reshape(block_count, block) ** 2, axis=1))
    levels = 20.0 * np.log10(np.maximum(rms, 1e-12))
    first = int(np.flatnonzero(levels >= levels.max() - range_db)[0])
    return first * block


def steady_segment(
    signal: np.ndarray, sample_rate: int, settings: HarmonicSettings
) -> tuple[np.ndarray, int, list[str]]:
    """Cut the analysis window: ``skip_attack_s`` after the attack, ``window_s`` long.

    Returns the segment, its first sample index and warnings. A recording that
    is too short for the full window gets a shorter window and a warning.
    """
    start = find_onset(signal, sample_rate, range_db=settings.onset_range_db)
    start += int(round(settings.skip_attack_s * sample_rate))
    wanted = int(round(settings.window_s * sample_rate))
    available = signal.size - start
    minimum = int(round(MIN_WINDOW_SECONDS * sample_rate))
    if available < minimum:
        raise ValueError(
            f"The recording is too short: {settings.skip_attack_s:.2f} s after the attack plus at least "
            f"{MIN_WINDOW_SECONDS:.2f} s of tone are needed."
        )
    warnings = []
    if available < wanted:
        warnings.append(f"Short window: {available / sample_rate:.2f} s instead of {settings.window_s:.2f} s")
    length = min(wanted, available)
    return signal[start : start + length], start, warnings


def find_peak(
    frequencies: np.ndarray,
    levels_db: np.ndarray,
    low_hz: float,
    high_hz: float,
    *,
    dominance_hz: float = 0.0,
) -> tuple[float, float] | None:
    """Highest local maximum strictly inside [low_hz, high_hz], refined by parabolic interpolation.

    The three dB values around the maximum are fitted with a parabola, whose
    vertex gives the peak's frequency and level between the FFT bins. Returns
    (frequency, level) or None when the range has no local maximum, for
    example when it only contains the rising flank of a peak outside it.

    With ``dominance_hz`` a maximum only counts if nothing within ± that
    distance is higher, also outside the range. This rejects the side lobes
    of a strong peak that lies just outside the range.
    """
    first = int(np.searchsorted(frequencies, low_hz, side="left"))
    last = int(np.searchsorted(frequencies, high_hz, side="right")) - 1
    first, last = max(first, 1), min(last, frequencies.size - 2)
    if last - first < 2:
        return None
    step = frequencies[1] - frequencies[0]
    inner = np.arange(first + 1, last)  # Indices with both neighbours inside the range
    values = levels_db[inner]
    is_max = (values > levels_db[inner - 1]) & (values >= levels_db[inner + 1])
    candidates = inner[is_max]
    reach = int(math.ceil(dominance_hz / step))
    if reach > 1:
        candidates = np.array([
            k for k in candidates if levels_db[k] >= levels_db[max(0, k - reach) : k + reach + 1].max()
        ], dtype=int)
    if candidates.size == 0:
        return None
    k = int(candidates[np.argmax(levels_db[candidates])])
    alpha, beta, gamma = levels_db[k - 1], levels_db[k], levels_db[k + 1]
    curvature = alpha - 2.0 * beta + gamma
    offset = 0.5 * (alpha - gamma) / curvature if curvature < 0 else 0.0
    return float(frequencies[k] + offset * step), float(beta - 0.25 * (alpha - gamma) * offset)


def local_noise_floor(
    frequencies: np.ndarray,
    levels_db: np.ndarray,
    centre_hz: float,
    half_width_hz: float,
    exclude: list[tuple[float, float]],
) -> float:
    """Mean noise level (dB) in centre ± half_width, leaving out the (low, high) ranges around peaks.

    The mean noise power is estimated robustly as median power / ln 2: for
    random noise the power in a bin is exponentially distributed, and its
    mean lies 1.59 dB above its median. The median ignores the side lobes of
    strong peaks, which a plain mean would not. (Measuring against the median
    itself would let the largest of many noise bins in a wide search range pass
    the 10 dB test far too often.)
    """
    keep = (frequencies >= centre_hz - half_width_hz) & (frequencies <= centre_hz + half_width_hz)
    for low, high in exclude:
        keep &= (frequencies < low) | (frequencies > high)
    if not np.any(keep):
        return float("nan")
    return float(np.median(levels_db[keep])) + MEDIAN_TO_MEAN_NOISE_DB


def _search_range(centre: float, f0: float, tolerance: float, step: float) -> tuple[float, float]:
    # ± tolerance, but never wider than ± f0/2 (neighbouring harmonics' ranges must not
    # overlap) and never narrower than two FFT steps (a peak needs neighbours to be seen).
    half = min(tolerance * centre, 0.5 * f0)
    half = max(half, 2.0 * step)
    return centre - half, centre + half


# --------------------------------------------------------------------------- analysis

def analyze_harmonics(
    signal: np.ndarray,
    sample_rate: int,
    nominal_f0: float,
    settings: HarmonicSettings | None = None,
    *,
    label: str = "",
) -> HarmonicProfile:
    """Measure the fundamental and harmonics H2 ... H<max_harmonics> of one mono recording."""
    settings = settings or HarmonicSettings()
    settings.validate()
    samples = np.asarray(signal, dtype=np.float64)
    if samples.ndim != 1 or samples.size == 0:
        raise ValueError("The analysis needs a non-empty mono signal.")
    if sample_rate <= 0:
        raise ValueError("Sample rate must be positive.")
    nyquist = sample_rate / 2.0
    if not 0 < nominal_f0 < nyquist:
        raise ValueError(f"The tone must be between 0 and {nyquist:.0f} Hz for this file.")

    segment, start, warnings = steady_segment(samples, sample_rate, settings)
    if np.max(np.abs(segment)) >= CLIP_LEVEL:
        warnings.append("Possible clipping in the window (samples at full scale)")

    spectrum = calculate_fft(segment, sample_rate, max_frequency=nyquist, zero_padding=settings.zero_padding)
    frequencies, levels = spectrum.frequencies, spectrum.amplitude_db
    step = float(frequencies[1] - frequencies[0])
    # A Hann main lobe is ± 2 bins of the unpadded FFT wide and its first side lobe lies 2.4 bins out.
    # 3 bins (in Hz) is used both to reject side lobes and to keep a peak out of its own noise floor.
    exclusion = FLOOR_EXCLUSION_BINS * sample_rate / segment.size

    def measure(centre: float, f0: float) -> tuple[tuple[float, float] | None, float]:
        """Peak (frequency, absolute level) in the search range around centre, and its local floor."""
        low, high = _search_range(centre, f0, settings.tolerance, step)
        peak = find_peak(frequencies, levels, low, min(high, nyquist), dominance_hz=exclusion)
        floor_centre = peak[0] if peak else centre
        exclude = [(peak[0] - exclusion, peak[0] + exclusion)] if peak else []
        floor = local_noise_floor(frequencies, levels, floor_centre, 0.5 * f0, exclude)
        return peak, floor

    base = dict(
        label=label,
        nominal_f0=float(nominal_f0),
        sample_rate=int(sample_rate),
        settings=settings,
        window_start_s=start / sample_rate,
        window_length_s=segment.size / sample_rate,
    )

    # Fundamental: searched around the frequency the user entered.
    peak, floor = measure(nominal_f0, nominal_f0)
    above = None if peak is None else peak[1] - floor
    if peak is None or above < settings.threshold_db:
        reason = "no peak" if peak is None else f"peak only {above:.1f} dB above the noise floor"
        warnings.append(
            f"Fundamental not found near {nominal_f0:.2f} Hz ± {settings.tolerance * 100:g} % ({reason})"
        )
        return HarmonicProfile(
            f0_hz=None, f0_cents=None, f0_above_floor_db=above, partials=(), warnings=tuple(warnings), **base
        )
    f0, reference_level = peak

    partials = []
    # Stiff-string model (piano): f_n = n * F * sqrt(1 + B n^2), and the measured f0 = F * sqrt(1 + B).
    # Then (f_n / (n f0))^2 - 1 = beta * (n^2 - 1) with beta = B / (1 + B). beta is fitted by least
    # squares to the partials found so far and used to predict where the next one lies.
    fit_numerator = fit_denominator = 0.0
    for number in range(2, int(settings.max_harmonics) + 1):
        centre = number * f0
        if settings.follow_inharmonicity and fit_denominator > 0:
            beta = max(0.0, fit_numerator / fit_denominator)
            centre *= math.sqrt(1.0 + beta * (number**2 - 1))
        if centre >= nyquist:
            partials.append(Partial(number=number, expected_hz=centre, analysable=False))
            continue
        peak, floor = measure(centre, f0)
        floor_db = floor - reference_level
        if peak is None:
            partials.append(Partial(number=number, expected_hz=centre, analysable=True, floor_db=floor_db))
            continue
        above = peak[1] - floor
        if above < settings.threshold_db:
            partials.append(Partial(
                number=number, expected_hz=centre, analysable=True, floor_db=floor_db, peak_above_floor_db=above
            ))
            continue
        frequency, level = peak
        partials.append(Partial(
            number=number,
            expected_hz=centre,
            analysable=True,
            found=True,
            frequency_hz=frequency,
            level_db=level - reference_level,
            cents=cents(frequency, number * f0),
            floor_db=floor_db,
            peak_above_floor_db=above,
        ))
        fit_numerator += ((frequency / (number * f0)) ** 2 - 1.0) * (number**2 - 1)
        fit_denominator += (number**2 - 1) ** 2

    return HarmonicProfile(
        f0_hz=f0,
        f0_cents=cents(f0, nominal_f0),
        f0_above_floor_db=reference_level - floor,
        partials=tuple(partials),
        warnings=tuple(warnings),
        **base,
    )


def analyze_file(
    path: str | Path, nominal_f0: float, settings: HarmonicSettings | None = None, *, label: str | None = None
) -> HarmonicProfile:
    """Load a WAV/FLAC/MP3 file as mono (its own sample rate is kept) and analyse it."""
    audio_path = Path(path)
    signal, sample_rate = load_audio(audio_path)
    if label is None:
        label = f"{audio_path.parent.name}/{audio_path.name}" if audio_path.parent.name else audio_path.name
    return analyze_harmonics(signal, sample_rate, nominal_f0, settings, label=label)


# --------------------------------------------------------------------------- measures

def spectral_centroid(profile: HarmonicProfile) -> float | None:
    """Amplitude-weighted mean frequency of the found peaks (fundamental included), in Hz.

    Uses linear amplitudes relative to the fundamental: sum(f_n * A_n) / sum(A_n).
    """
    if profile.f0_hz is None:
        return None
    weighted = profile.f0_hz * 1.0
    total = 1.0
    for partial in profile.partials:
        if partial.found:
            weighted += partial.frequency_hz * partial.amplitude
            total += partial.amplitude
    return weighted / total


def odd_even_ratio_db(profile: HarmonicProfile) -> float | None:
    """10 log10(energy of found odd harmonics H3, H5 ... / energy of found even harmonics H2, H4 ...).

    The fundamental is left out because it is the reference of all levels.
    None when either group has no found harmonic.
    """
    odd = sum(p.amplitude**2 for p in profile.partials if p.found and p.number % 2 == 1)
    even = sum(p.amplitude**2 for p in profile.partials if p.found and p.number % 2 == 0)
    if odd == 0 or even == 0:
        return None
    return 10.0 * math.log10(odd / even)


def compare_profiles(first: HarmonicProfile, second: HarmonicProfile) -> ProfileComparison:
    """Cosine similarity and mean |dB difference| of two harmonic profiles.

    The vectors hold the linear amplitudes of H2, H3 ... relative to H1. H1 is
    left out because it is 1 in every profile and would only inflate the
    similarity. Missing harmonics:

    * found in one file only: the other file's local noise floor is used, since
      the harmonic can at most be that strong there;
    * missing in both files, or above either file's Nyquist frequency: the
      harmonic is left out of this pair's comparison.
    """
    if first.f0_hz is None or second.f0_hz is None:
        return ProfileComparison(None, None, 0)
    others = {partial.number: partial for partial in second.partials}
    levels_a, levels_b = [], []
    for a in first.partials:
        b = others.get(a.number)
        if b is None or not (a.analysable and b.analysable) or not (a.found or b.found):
            continue
        level_a = a.level_db if a.found else a.floor_db
        level_b = b.level_db if b.found else b.floor_db
        if level_a is None or level_b is None or not (math.isfinite(level_a) and math.isfinite(level_b)):
            continue
        levels_a.append(level_a)
        levels_b.append(level_b)
    if not levels_a:
        return ProfileComparison(None, None, 0)
    db_a, db_b = np.asarray(levels_a), np.asarray(levels_b)
    amp_a, amp_b = 10.0 ** (db_a / 20.0), 10.0 ** (db_b / 20.0)
    similarity = float(np.dot(amp_a, amp_b) / (np.linalg.norm(amp_a) * np.linalg.norm(amp_b)))
    return ProfileComparison(min(similarity, 1.0), float(np.mean(np.abs(db_a - db_b))), len(levels_a))


def similarity_matrix(profiles: list[HarmonicProfile]) -> list[list[ProfileComparison]]:
    """Compare every profile with every other one. The matrix is symmetric."""
    count = len(profiles)
    matrix: list[list[ProfileComparison | None]] = [[None] * count for _ in range(count)]
    for row in range(count):
        for column in range(row, count):
            comparison = compare_profiles(profiles[row], profiles[column])
            matrix[row][column] = matrix[column][row] = comparison
    return matrix
