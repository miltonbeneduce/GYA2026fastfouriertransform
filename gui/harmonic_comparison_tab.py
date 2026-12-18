"""User interface for comparing harmonic peaks between several recordings of the same tone.

All calculations live in core.harmonic_analysis; this module only collects
the settings, runs the analysis for every listed file and fills two tables:
one row per file, and an all-against-all similarity matrix.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.harmonic_analysis import (
    HarmonicProfile,
    HarmonicSettings,
    Partial,
    ProfileComparison,
    analyze_file,
    similarity_matrix,
)
from core.notes import parse_tone
from gui.file_list import AUDIO_EXTENSIONS, AUDIO_FILTER, FileListWidget, progress_dialog

DASH = "–"
ZERO_PADDING_CHOICES = (1, 2, 4, 8, 16)

# Sequential one-hue ramp (light -> dark blue) for the matrix: darker = more alike.
SEQUENTIAL_BLUE = (
    "#cce3fd", "#b6d5f8", "#9dc8f7", "#84b9f3", "#6aabf1", "#519ced", "#338ced",
    "#257de0", "#2370cd", "#1b64be", "#1757ac", "#0f4a96", "#0e3d7e",
)

SUMMARY_COLUMNS = (
    ("f0 (Hz)", "Measured fundamental frequency: the peak of H1, refined by parabolic interpolation."),
    ("Δ cent", "Deviation of the measured fundamental from the entered tone, in cent "
               "(100 cent = 1 semitone). Positive = sharp, negative = flat."),
    ("Found", "Number of overtones (H2 and up) found at least the threshold above the local noise floor."),
    ("Centroid (Hz)", "Spectral centroid: the amplitude-weighted mean frequency of the found peaks, "
                      "fundamental included. A higher value means a brighter sound."),
    ("Centroid ×f0", "The spectral centroid divided by the measured fundamental, "
                     "so that recordings of different tones can be compared."),
    ("Odd/even (dB)", "Energy of the odd overtones (H3, H5 …) relative to the even ones (H2, H4 …). "
                      "Positive = odd overtones dominate (hollow, clarinet-like sound)."),
    ("Warnings", "Problems found in the recording or the analysis. Hover over a cell for the full text."),
)
LEVEL_TOOLTIP = ("Level of harmonic {n} relative to the fundamental, in dB (0 dB = as strong as the "
                 "fundamental, -6 dB = half its amplitude). – = not found above the noise floor.")
CENTS_TOOLTIP = ("Deviation of harmonic {n} from exactly {n} × f0, in cent (inharmonicity). "
                 "Positive = the harmonic is sharp. – = not found.")
HEADER_TEXT_WIDTH = 290  # Pixels for a row label before it is shortened
MATRIX_MODES = ("Similarity (%)", "Mean |ΔdB|")
MATRIX_TOOLTIP = (
    "Similarity (%): cosine similarity of the two files' overtone amplitudes (H2 and up, relative to "
    "the fundamental). 100 % = the same shape. It is dominated by the strongest overtones.\n"
    "Mean |ΔdB|: the average level difference per overtone, in dB. Every overtone counts equally.\n"
    "An overtone found in only one file is compared with the other file's noise floor; "
    "one missing in both files is left out."
)


def _format(value: float | None, spec: str) -> str:
    return DASH if value is None else format(value, spec)


def _ramp_color(fraction: float) -> QColor:
    """Colour at fraction 0 (lightest) ... 1 (darkest) of the sequential ramp."""
    position = min(max(fraction, 0.0), 1.0) * (len(SEQUENTIAL_BLUE) - 1)
    index = min(int(position), len(SEQUENTIAL_BLUE) - 2)
    low, high = QColor(SEQUENTIAL_BLUE[index]), QColor(SEQUENTIAL_BLUE[index + 1])
    weight = position - index
    return QColor(
        round(low.red() + (high.red() - low.red()) * weight),
        round(low.green() + (high.green() - low.green()) * weight),
        round(low.blue() + (high.blue() - low.blue()) * weight),
    )


def _text_color_for(background: QColor) -> QColor:
    """Black or white text, whichever contrasts more with the background (WCAG luminance)."""
    def channel(value: int) -> float:
        value /= 255.0
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    luminance = (0.2126 * channel(background.red()) + 0.7152 * channel(background.green())
                 + 0.0722 * channel(background.blue()))
    contrast_black = (luminance + 0.05) / 0.05
    contrast_white = 1.05 / (luminance + 0.05)
    return QColor("#111111") if contrast_black >= contrast_white else QColor("#ffffff")


def _item(text: str, tooltip: str = "", align_right: bool = True) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    if align_right:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    if tooltip:
        item.setToolTip(tooltip)
    return item


def _partial_tooltip(partial: Partial | None, profile: HarmonicProfile, number: int) -> str:
    threshold = profile.settings.threshold_db
    if partial is None:
        return f"H{number} was not analysed because the fundamental was not found."
    if not partial.analysable:
        return (f"H{number} ({partial.expected_hz:.0f} Hz) lies above this file's Nyquist frequency "
                f"({profile.sample_rate / 2:.0f} Hz) and cannot be measured.")
    if partial.found:
        return (f"H{number}: {partial.frequency_hz:.2f} Hz, {partial.level_db:+.1f} dB, "
                f"{partial.cents:+.1f} cent; {partial.peak_above_floor_db:.1f} dB above the noise floor.")
    if partial.peak_above_floor_db is None:
        return f"H{number} not found: no peak near {partial.expected_hz:.1f} Hz."
    return (f"H{number} not found: the highest peak near {partial.expected_hz:.1f} Hz is only "
            f"{partial.peak_above_floor_db:.1f} dB above the noise floor (the threshold is {threshold:g} dB).")


class HarmonicComparisonTab(QWidget):
    """Numerical comparison of the harmonic peaks of several recordings of the same tone."""

    def __init__(self) -> None:
        super().__init__()
        self.profiles: list[HarmonicProfile] = []
        self.matrix: list[list[ProfileComparison]] = []
        self.cent_columns: list[int] = []

        self.file_list = FileListWidget(Path("data", "raw_audio"), AUDIO_EXTENSIONS, AUDIO_FILTER, append=True)
        self.file_list.paths_changed.connect(self._on_inputs_changed)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Recordings of the same tone – add files from as many folders as you like "
            "(originals or noise-reduced files)."
        ))
        layout.addWidget(self.file_list)
        layout.addWidget(self._build_settings())

        self.analyze_button = QPushButton("Analyze all")
        self.analyze_button.setEnabled(False)
        self.analyze_button.clicked.connect(self.analyze_all)
        self.status_label = QLabel("Add recordings and enter the tone that was played.")
        self.status_label.setWordWrap(True)
        action_row = QHBoxLayout()
        action_row.addWidget(self.analyze_button)
        action_row.addWidget(self.status_label, stretch=1)
        layout.addLayout(action_row)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(self._build_results_panel())
        splitter.addWidget(self._build_matrix_panel())
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        layout.addWidget(splitter, stretch=1)
        self._update_tone_label()

    # ------------------------------------------------------------------ layout

    def _build_settings(self) -> QGroupBox:
        self.tone_edit = QLineEdit()
        self.tone_edit.setPlaceholderText("A4 or 440 Hz")
        self.tone_edit.setToolTip("The tone that was played: a note name (A4, Bb3, C#5) or a frequency in Hz.")
        self.tone_edit.textChanged.connect(self._update_tone_label)
        self.tone_edit.textChanged.connect(self._on_inputs_changed)
        self.tone_edit.returnPressed.connect(self.analyze_all)
        self.tone_label = QLabel()
        self.tone_label.setMinimumWidth(110)

        defaults = HarmonicSettings()
        self.harmonics_spin = QSpinBox()
        self.harmonics_spin.setRange(1, 40)
        self.harmonics_spin.setMaximumWidth(110)
        self.harmonics_spin.setValue(defaults.max_harmonics)
        self.harmonics_spin.setToolTip("Highest harmonic analysed. H1 is the fundamental, so 15 means H2–H15.")
        self.threshold_spin = self._double_spin(0, 60, defaults.threshold_db, 1.0, 1, " dB")
        self.threshold_spin.setToolTip(
            "A peak counts as found when it is at least this far above the local noise floor."
        )
        self.tolerance_spin = self._double_spin(0.5, 20, defaults.tolerance * 100, 0.5, 1, " %")
        self.tolerance_spin.setToolTip(
            "Each harmonic is searched for within ± this much of its expected frequency n × f0."
        )
        self.skip_spin = self._double_spin(0, 5, defaults.skip_attack_s, 0.05, 2, " s")
        self.skip_spin.setToolTip("Time skipped after the attack, so that only the steady part is analysed.")
        self.window_spin = self._double_spin(0.10, 5, defaults.window_s, 0.05, 2, " s")
        self.window_spin.setToolTip(
            "Length of the analysed window. The same length is used for every file. "
            "Frequency resolution = 1 / window length (0.50 s gives 2 Hz)."
        )
        self.padding_combo = QComboBox()
        self.padding_combo.setMaximumWidth(110)
        for factor in ZERO_PADDING_CHOICES:
            self.padding_combo.addItem(f"×{factor}", factor)
        self.padding_combo.setCurrentIndex(ZERO_PADDING_CHOICES.index(defaults.zero_padding))
        self.padding_combo.setToolTip(
            "Zero padding: the FFT is this many times longer than the window, which samples the "
            "spectrum more finely and makes the peak positions more precise."
        )
        self.follow_check = QCheckBox("Follow inharmonicity")
        self.follow_check.setToolTip(
            "For pianos: move each search range to where the overtones found so far predict the next one "
            "(stiff-string model). Off: search around exactly n × f0."
        )
        for spin in (self.harmonics_spin, self.threshold_spin, self.tolerance_spin, self.skip_spin, self.window_spin):
            spin.valueChanged.connect(self._on_inputs_changed)
        self.padding_combo.currentIndexChanged.connect(self._on_inputs_changed)
        self.follow_check.toggled.connect(self._on_inputs_changed)

        self.tone_edit.setMaximumWidth(140)
        tone_row = QHBoxLayout()
        tone_row.addWidget(self.tone_edit)
        tone_row.addWidget(self.tone_label)
        grid = QGridLayout()
        cells = (
            (0, 0, "Tone", tone_row),
            (0, 2, "Max harmonic", self.harmonics_spin),
            (0, 4, "Threshold", self.threshold_spin),
            (0, 6, "Search range ±", self.tolerance_spin),
            (1, 0, "Skip attack", self.skip_spin),
            (1, 2, "Window", self.window_spin),
            (1, 4, "Zero padding", self.padding_combo),
        )
        for row, column, text, widget in cells:
            grid.addWidget(QLabel(text), row, column)
            if isinstance(widget, QHBoxLayout):
                grid.addLayout(widget, row, column + 1)
            else:
                grid.addWidget(widget, row, column + 1)
        grid.addWidget(self.follow_check, 1, 6, 1, 2)
        grid.setColumnStretch(8, 1)  # Extra width goes to the right, not into the fields
        box = QGroupBox("Settings")
        box.setLayout(grid)
        return box

    @staticmethod
    def _double_spin(low: float, high: float, value: float, step: float, decimals: int, suffix: str) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(low, high)
        spin.setDecimals(decimals)
        spin.setSingleStep(step)
        spin.setValue(value)
        spin.setSuffix(suffix)
        spin.setMaximumWidth(110)
        return spin

    def _build_results_panel(self) -> QWidget:
        heading = QLabel("Per file")
        heading.setStyleSheet("font-weight: 600;")
        self.show_cents_check = QCheckBox("Show cent columns")
        self.show_cents_check.setChecked(True)
        self.show_cents_check.toggled.connect(self._update_cent_columns)
        header_row = QHBoxLayout()
        header_row.addWidget(heading)
        header_row.addStretch()
        header_row.addWidget(self.show_cents_check)

        self.results_table = self._new_table()
        panel = QWidget()
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.addLayout(header_row)
        panel_layout.addWidget(self.results_table)
        return panel

    def _build_matrix_panel(self) -> QWidget:
        heading = QLabel("All against all")
        heading.setStyleSheet("font-weight: 600;")
        heading.setToolTip(MATRIX_TOOLTIP)
        self.matrix_combo = QComboBox()
        self.matrix_combo.addItems(MATRIX_MODES)
        self.matrix_combo.setToolTip(MATRIX_TOOLTIP)
        self.matrix_combo.currentIndexChanged.connect(self._fill_matrix_table)
        self.scale_label = QLabel()
        self.scale_label.setWordWrap(True)
        header_row = QHBoxLayout()
        header_row.addWidget(heading)
        header_row.addWidget(QLabel("Show:"))
        header_row.addWidget(self.matrix_combo)
        header_row.addWidget(self.scale_label, stretch=1)

        self.matrix_table = self._new_table()
        panel = QWidget()
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.addLayout(header_row)
        panel_layout.addWidget(self.matrix_table)
        return panel

    @staticmethod
    def _new_table() -> QTableWidget:
        table = QTableWidget()
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        table.setAlternatingRowColors(False)
        header = table.verticalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        return table

    # ------------------------------------------------------------------ actions

    def _settings(self) -> HarmonicSettings:
        return HarmonicSettings(
            max_harmonics=self.harmonics_spin.value(),
            threshold_db=self.threshold_spin.value(),
            tolerance=self.tolerance_spin.value() / 100.0,
            skip_attack_s=self.skip_spin.value(),
            window_s=self.window_spin.value(),
            zero_padding=int(self.padding_combo.currentData()),
            follow_inharmonicity=self.follow_check.isChecked(),
        )

    def _update_tone_label(self, *_args) -> None:
        text = self.tone_edit.text().strip()
        if not text:
            self.tone_label.setText("")
            return
        try:
            self.tone_label.setText(f"= {parse_tone(text):.2f} Hz")
            self.tone_label.setStyleSheet("")
        except ValueError:
            self.tone_label.setText("not a tone")
            self.tone_label.setStyleSheet("color: #d03b3b;")

    def _on_inputs_changed(self, *_args) -> None:
        self.analyze_button.setEnabled(bool(self.file_list.paths()))
        if self.profiles:
            self.status_label.setText("The files or settings have changed – press Analyze all to update the tables.")

    def analyze_all(self) -> None:
        paths = self.file_list.paths()
        if not paths:
            return
        try:
            nominal_f0 = parse_tone(self.tone_edit.text())
        except ValueError as error:
            QMessageBox.warning(self, "Enter the tone", str(error))
            self.tone_edit.setFocus()
            return
        settings = self._settings()

        progress = progress_dialog(self, "Analyzing harmonics…", len(paths))
        profiles: list[HarmonicProfile] = []
        failed: list[str] = []
        for index, path in enumerate(paths):
            if progress.wasCanceled():
                break
            progress.setLabelText(f"Analyzing {path.name} ({index + 1}/{len(paths)})…")
            QApplication.processEvents()
            try:
                profiles.append(analyze_file(path, nominal_f0, settings))
            except (OSError, RuntimeError, ValueError) as error:
                failed.append(f"{path.parent.name}/{path.name}: {error}")
            progress.setValue(index + 1)
        progress.close()

        self.profiles = profiles
        self.matrix = similarity_matrix(profiles)
        self._fill_results_table()
        self._fill_matrix_table()
        missing_f0 = sum(profile.f0_hz is None for profile in profiles)
        message = f"Analyzed {len(profiles)} of {len(paths)} file(s) at {nominal_f0:.2f} Hz."
        if missing_f0:
            message += f" The fundamental was not found in {missing_f0} file(s); see Warnings."
        self.status_label.setText(message)
        if failed:
            QMessageBox.warning(self, "Some files could not be analysed", "\n".join(failed))

    # ------------------------------------------------------------------ tables

    def _set_row_headers(self, table: QTableWidget) -> None:
        """'1. folder/file' without the extension; long names are shortened in the middle."""
        metrics = table.verticalHeader().fontMetrics()
        for row, profile in enumerate(self.profiles):
            folder, _, name = profile.label.rpartition("/")
            stem = name.rsplit(".", 1)[0] if "." in name else name
            text = f"{row + 1}. {folder + '/' if folder else ''}{stem}"
            header = QTableWidgetItem(metrics.elidedText(text, Qt.TextElideMode.ElideMiddle, HEADER_TEXT_WIDTH))
            header.setToolTip(profile.label)
            table.setVerticalHeaderItem(row, header)

    def _fill_results_table(self) -> None:
        table = self.results_table
        table.clear()
        max_harmonic = self.profiles[0].settings.max_harmonics if self.profiles else 0
        headers = list(SUMMARY_COLUMNS)
        self.cent_columns = []
        for number in range(2, max_harmonic + 1):
            headers.append((f"H{number} dB", LEVEL_TOOLTIP.format(n=number)))
            self.cent_columns.append(len(headers))
            headers.append((f"H{number} ¢", CENTS_TOOLTIP.format(n=number)))
        table.setColumnCount(len(headers))
        table.setRowCount(len(self.profiles))
        for column, (text, tooltip) in enumerate(headers):
            header = QTableWidgetItem(text)
            header.setToolTip(tooltip)
            table.setHorizontalHeaderItem(column, header)
        self._set_row_headers(table)

        for row, profile in enumerate(self.profiles):
            window = (f"Window {profile.window_start_s:.2f}–{profile.window_start_s + profile.window_length_s:.2f} s, "
                      f"{profile.sample_rate} Hz sample rate.")
            f0_tooltip = window
            if profile.f0_above_floor_db is not None:
                f0_tooltip += f" The fundamental is {profile.f0_above_floor_db:.1f} dB above the noise floor."
            values = (
                (_format(profile.f0_hz, ".2f"), f0_tooltip),
                (_format(profile.f0_cents, "+.1f"), ""),
                (str(profile.found_count) if profile.f0_hz is not None else DASH, ""),
                (_format(profile.centroid_hz, ".0f"), ""),
                (_format(profile.centroid_ratio, ".2f"), ""),
                (_format(profile.odd_even_db, "+.1f"), ""),
            )
            for column, (text, tooltip) in enumerate(values):
                table.setItem(row, column, _item(text, tooltip))
            warnings = "; ".join(profile.warnings)
            table.setItem(row, len(values), _item(warnings or "", "\n".join(profile.warnings), align_right=False))
            column = len(SUMMARY_COLUMNS)
            for number in range(2, max_harmonic + 1):
                partial = profile.partial(number)
                tooltip = _partial_tooltip(partial, profile, number)
                found = partial is not None and partial.found
                table.setItem(row, column, _item(_format(partial.level_db if found else None, "+.1f"), tooltip))
                table.setItem(row, column + 1, _item(_format(partial.cents if found else None, "+.1f"), tooltip))
                column += 2

        table.resizeColumnsToContents()
        warnings_column = len(SUMMARY_COLUMNS) - 1
        table.setColumnWidth(warnings_column, min(table.columnWidth(warnings_column), 220))
        self._update_cent_columns()

    def _update_cent_columns(self, *_args) -> None:
        for column in self.cent_columns:
            self.results_table.setColumnHidden(column, not self.show_cents_check.isChecked())

    def _fill_matrix_table(self, *_args) -> None:
        table = self.matrix_table
        table.clear()
        count = len(self.profiles)
        table.setRowCount(count)
        table.setColumnCount(count)
        self._set_row_headers(table)
        for column, profile in enumerate(self.profiles):
            header = QTableWidgetItem(str(column + 1))
            header.setToolTip(profile.label)
            table.setHorizontalHeaderItem(column, header)

        show_similarity = self.matrix_combo.currentIndex() == 0

        def value_of(comparison: ProfileComparison) -> float | None:
            if show_similarity:
                return None if comparison.similarity is None else 100.0 * comparison.similarity
            return comparison.mean_abs_db

        off_diagonal = [value_of(self.matrix[row][column]) for row in range(count) for column in range(count)
                        if row != column and value_of(self.matrix[row][column]) is not None]
        low, high = (min(off_diagonal), max(off_diagonal)) if off_diagonal else (0.0, 0.0)

        for row in range(count):
            for column in range(count):
                comparison = self.matrix[row][column]
                value = value_of(comparison)
                if value is None:
                    text = DASH
                    tooltip = ("Cannot be compared: the fundamental was not found, "
                               "or the files have no overtone in common.")
                else:
                    text = f"{value:.1f} %" if show_similarity else f"{value:.1f} dB"
                    tooltip = (f"{self.profiles[row].label}\nvs {self.profiles[column].label}\n"
                               f"Similarity {100 * comparison.similarity:.1f} %, "
                               f"mean |ΔdB| {comparison.mean_abs_db:.1f} dB "
                               f"over {comparison.harmonics_used} overtone(s).")
                item = _item(text, tooltip)
                if value is not None and row != column:
                    if high > low:
                        fraction = (value - low) / (high - low)
                        if not show_similarity:
                            fraction = 1.0 - fraction  # A small difference is dark too
                    else:
                        fraction = 0.5
                    background = _ramp_color(fraction)
                    item.setBackground(background)
                    item.setForeground(_text_color_for(background))
                table.setItem(row, column, item)
        table.resizeColumnsToContents()

        if not off_diagonal:
            self.scale_label.setText("")
        elif show_similarity:
            self.scale_label.setText(
                f"Colour: darker = more alike. Lightest {low:.1f} %, darkest {high:.1f} % in this matrix. "
                "The diagonal compares each file with itself."
            )
        else:
            self.scale_label.setText(
                f"Colour: darker = more alike. Darkest {low:.1f} dB, lightest {high:.1f} dB in this matrix. "
                "The diagonal compares each file with itself."
            )
