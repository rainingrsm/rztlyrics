"""Сборка ASS-субтитров из строк песни и их таймингов."""

import re
from collections.abc import Iterator
from itertools import cycle

from PIL import ImageFont

from renderer.models import RenderSpec
from renderer.validation import (
    RenderValidationError,
    timing_words,
    validate_line_timings,
    validate_spec,
)

FONT_NAME = "DejaVu Sans"
FONT_FILENAME = "DejaVuSans-Bold.ttf"
REGULAR_FONT_FILENAME = "DejaVuSans.ttf"
FONT_SIZE = 64
FALLBACK_FONT_SIZE = 48
FRAME_WIDTH, FRAME_HEIGHT = 720, 1280
FRAME_RATE = 30
MARGIN_X, MARGIN_Y = 64, 36
MAX_WORDS_PER_PHRASE = 3
PHRASE_HOLD_MS = 750
LONG_PAUSE_MS = 10_000
NOTE_STEP_MS = 600
MIN_INTRO_OUTRO_NOTES_MS = 2_000
SHORT_NOTE_PATTERN = (1, 2, 3)
LONG_NOTE_PATTERN = (1, 2, 3, 4, 3, 2, 1, 2, 4, 2, 3)
MIN_SYLLABLE_WORD_LENGTH = 6
WORD_PART = re.compile(r"[а-яё]+|[a-z]+", re.IGNORECASE)
RUSSIAN_VOWEL = re.compile(r"[аеёиоуыэюя]", re.IGNORECASE)
ENGLISH_VOWELS = re.compile(r"[aeiouy]+", re.IGNORECASE)
ENGLISH_ONSET = re.compile(r"(?:[bcfgkp]l|[bcdfgkpt]r|[cpstw]h|s[kpt])$", re.IGNORECASE)


def format_timestamp(ms: int) -> str:
    """Перевести миллисекунды в H:MM:SS.cc, отбрасывая остаток меньше 10 мс."""
    if type(ms) is not int:
        raise TypeError("Время должно быть целым числом миллисекунд")
    if ms < 0:
        raise ValueError("Время не может быть отрицательным")

    cs = ms // 10  # отбрасываем остаток меньше 10 мс
    seconds, cs = divmod(cs, 100)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)

    return f"{hours}:{minutes:02}:{seconds:02}.{cs:02}"


def escape_text(text: str) -> str:
    """Подготовить пользовательский текст для поля Text в ASS."""
    if not isinstance(text, str):
        raise TypeError("Текст должен быть строкой")

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # Невидимый WORD JOINER отделяет буквальный слеш от следующего символа.
    return text.translate(str.maketrans({"\\": "\\\u2060", "{": r"\{", "}": r"\}", "\n": r"\N"}))


def wrap_text(
    text: str, max_width_px: int, font_size: int, *, font_filename: str = REGULAR_FONT_FILENAME
) -> str:
    """Перенести обычный текст до вызова escape_text, сохранив явные переносы."""
    if not isinstance(text, str):
        raise TypeError("Текст должен быть строкой")
    if type(max_width_px) is not int or type(font_size) is not int:
        raise TypeError("Ширина и размер шрифта должны быть целыми числами")
    if max_width_px <= 0 or font_size <= 0:
        raise ValueError("Ширина и размер шрифта должны быть положительными")

    font = ImageFont.truetype(font_filename, font_size)
    width = min(max_width_px, FRAME_WIDTH - 2 * MARGIN_X)
    max_lines = (FRAME_HEIGHT - 2 * MARGIN_Y) // sum(font.getmetrics())
    lines = []
    for paragraph in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        while True:
            if len(lines) >= max_lines:
                raise ValueError("Текст не помещается по высоте в безопасную область кадра")
            for end in range(1, len(paragraph) + 1):
                left, _, right, _ = font.getbbox(paragraph[:end])
                if right - left > width:
                    break
            else:
                lines.append(paragraph)
                break

            if end == 1:
                raise ValueError("Символ не помещается по ширине в безопасную область кадра")
            space = paragraph.rfind(" ", 1, end)
            if space > 0:
                lines.append(paragraph[:space])
                paragraph = paragraph[space + 1 :]
            else:
                lines.append(paragraph[: end - 1])
                paragraph = paragraph[end - 1 :]
            if not paragraph:
                break
    return "\n".join(lines)


def _first_frame(milliseconds: int) -> int:
    # ASS rounds down to centiseconds.
    return (milliseconds // 10 * FRAME_RATE + 99) // 100


def _phrase_spans(word_count: int, progressive: bool) -> Iterator[tuple[int, int]]:
    phrase_count = (word_count + MAX_WORDS_PER_PHRASE - 1) // MAX_WORDS_PER_PHRASE
    words_per_phrase, extra_words = divmod(word_count, phrase_count)
    first = 0
    for phrase in range(phrase_count):
        stop = first + words_per_phrase + (phrase < extra_words)
        for last in range(first if progressive else stop - 1, stop):
            yield first, last
        first = stop


def _estimate_intervals(
    start_ms: int, end_ms: int, weights: list[int]
) -> Iterator[tuple[int, int]]:
    first_frame = _first_frame(start_ms)
    spare_frames = _first_frame(end_ms) - first_frame - len(weights)
    total_weight = sum(weights)
    elapsed_weight = 0
    for index, weight in enumerate(weights, start=1):
        elapsed_weight += weight
        frame = first_frame + index + spare_frames * elapsed_weight // total_weight
        boundary = end_ms if index == len(weights) else frame * 1000 // FRAME_RATE
        yield start_ms, boundary
        start_ms = boundary


def _syllable_boundaries(word: str) -> list[int]:
    """Approximate syllable boundaries for revealing long Russian and English words."""
    boundaries = []
    for part in WORD_PART.finditer(word):
        letters = part.group()
        if len(letters) < MIN_SYLLABLE_WORD_LENGTH:
            continue
        is_english = letters.isascii()
        vowel_pattern = ENGLISH_VOWELS if is_english else RUSSIAN_VOWEL
        vowels = list(vowel_pattern.finditer(letters))
        if is_english and vowels and vowels[-1].start() == len(letters) - 1 and letters[-1] in "eE":
            vowels.pop()
        for left, right in zip(vowels, vowels[1:]):
            cluster = letters[left.end() : right.start()]
            if is_english and ENGLISH_ONSET.search(cluster):
                onset = 2
            elif cluster and cluster[-1].lower() not in "йьъ":
                onset = 1
            else:
                onset = 0
            boundaries.append(part.start() + right.start() - onset)
    return boundaries


def _note_cues(
    start_ms: int, end_ms: int, pattern: tuple[int, ...]
) -> Iterator[tuple[int, int, str]]:
    for start, count in zip(range(start_ms, end_ms, NOTE_STEP_MS), cycle(pattern)):
        end = min(start + NOTE_STEP_MS, end_ms)
        if _first_frame(start) < _first_frame(end):
            yield start, end, " ".join(["♪"] * count)


def _timed_phrases(spec: RenderSpec) -> Iterator[tuple[int, int, str]]:
    starts = [
        line.word_timings[0].start_ms if line.has_word_timings else line.start_ms
        for line in spec.lines
    ]
    intro = starts[0]
    if intro >= MIN_INTRO_OUTRO_NOTES_MS:
        pattern = LONG_NOTE_PATTERN if intro >= LONG_PAUSE_MS else SHORT_NOTE_PATTERN
        yield from _note_cues(0, intro, pattern)
    for line_index, line in enumerate(spec.lines):
        words = timing_words(line.text)
        progressive = True
        if line.has_word_timings:
            spans = list(_phrase_spans(len(words), progressive=True))
            intervals = [(word.start_ms, word.end_ms) for word in line.word_timings]
        else:
            available_frames = _first_frame(line.end_ms) - _first_frame(line.start_ms)
            # Keep legacy short intervals renderable by revealing full groups when necessary.
            progressive = available_frames >= len(words)
            spans = list(_phrase_spans(len(words), progressive))
            if available_frames < len(spans):
                raise RenderValidationError(
                    f"lines[{line_index}].end_ms",
                    "Увеличьте интервал строки, чтобы успели отобразиться все фразы.",
                )
            word_weights = [
                max(1, sum(character.isalnum() for character in line.text[first:last]))
                for first, last in words
            ]
            weights = [
                word_weights[last] if progressive else sum(word_weights[first : last + 1])
                for first, last in spans
            ]
            intervals = list(_estimate_intervals(line.start_ms, line.end_ms, weights))

        outro = line_index == len(spec.lines) - 1
        gap_end = spec.duration_ms if outro else starts[line_index + 1]
        line_end = intervals[-1][1]
        gap = gap_end - line_end
        hold_until = line_end + min(PHRASE_HOLD_MS, gap // 2 if outro else gap)
        for index, ((first, last), (start_ms, end_ms)) in enumerate(
            zip(spans, intervals, strict=True)
        ):
            start = 0 if first == 0 else words[first][0]
            end = len(line.text) if last == len(words) - 1 else words[last][1]
            visible_until = intervals[index + 1][0] if index + 1 < len(intervals) else hold_until
            word_start = words[last][0]
            boundaries = _syllable_boundaries(line.text[word_start:end]) if progressive else []
            if boundaries and _first_frame(end_ms) - _first_frame(start_ms) > len(boundaries):
                parts = _estimate_intervals(start_ms, end_ms, [1] * (len(boundaries) + 1))
                for boundary in boundaries:
                    _, next_ms = next(parts)
                    yield start_ms, next_ms, line.text[start : word_start + boundary]
                    start_ms = next_ms
            yield start_ms, visible_until, line.text[start:end]
        if outro:
            if gap > LONG_PAUSE_MS:
                yield from _note_cues(hold_until, gap_end, LONG_NOTE_PATTERN)
            elif gap >= MIN_INTRO_OUTRO_NOTES_MS:
                yield from _note_cues(hold_until, gap_end, SHORT_NOTE_PATTERN)
        elif gap > LONG_PAUSE_MS:
            yield from _note_cues(hold_until, gap_end, (1, 2, 3, 2))


def build_ass(spec: RenderSpec, *, line_timings_only: bool = False) -> str:
    """Собрать ASS с появлением слов в коротких фразах."""
    validate_spec(spec)

    rows = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {FRAME_WIDTH}",
        f"PlayResY: {FRAME_HEIGHT}",
        "WrapStyle: 0" if line_timings_only else "WrapStyle: 2",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{FONT_NAME},{FONT_SIZE},&H00FFFFFF,&H00FFFFFF,"
        "&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,0,0,"
        f"5,{MARGIN_X},{MARGIN_X},{MARGIN_Y},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    max_width = FRAME_WIDTH - 2 * MARGIN_X
    cues = (
        (
            (*validate_line_timings(line, f"lines[{index}]"), line.text)
            for index, line in enumerate(spec.lines)
        )
        if line_timings_only
        else _timed_phrases(spec)
    )
    for start_ms, end_ms, phrase in cues:
        start = format_timestamp(start_ms)
        end = format_timestamp(end_ms)
        override = ""
        if line_timings_only:
            wrapped = re.sub(r"\r\n|[\r\n]", " ", phrase)
        else:
            try:
                wrapped = wrap_text(phrase, max_width, FONT_SIZE, font_filename=FONT_FILENAME)
            except ValueError:
                override = rf"{{\fs{FALLBACK_FONT_SIZE}}}"
                try:
                    wrapped = wrap_text(
                        phrase, max_width, FALLBACK_FONT_SIZE, font_filename=FONT_FILENAME
                    )
                except ValueError:
                    # Keep lines that fit only at the original size and weight renderable.
                    wrapped = wrap_text(phrase, max_width, FALLBACK_FONT_SIZE)
                    override = rf"{{\fs{FALLBACK_FONT_SIZE}\b0}}"
        text = override + escape_text(wrapped)
        rows.append(f"Dialogue: 0,{start},{end},Default,,0,0,0,,{text}")

    return "\n".join(rows)
