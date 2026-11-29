"""Сборка ASS-субтитров из строк песни и их таймингов."""

from collections.abc import Iterator

from PIL import ImageFont

from renderer.models import RenderSpec
from renderer.validation import RenderValidationError, timing_words, validate_spec

FONT_NAME = "DejaVu Sans"
FONT_FILENAME = "DejaVuSans-Bold.ttf"
REGULAR_FONT_FILENAME = "DejaVuSans.ttf"
FONT_SIZE = 64
FALLBACK_FONT_SIZE = 48
FRAME_WIDTH, FRAME_HEIGHT = 720, 1280
FRAME_RATE = 30
MARGIN_X, MARGIN_Y = 64, 36
MAX_WORDS_PER_PHRASE = 3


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


def _timed_phrases(spec: RenderSpec) -> Iterator[tuple[int, int, str]]:
    for line_index, line in enumerate(spec.lines):
        words = timing_words(line.text)
        if line.has_word_timings:
            spans = list(_phrase_spans(len(words), progressive=True))
            intervals = ((word.start_ms, word.end_ms) for word in line.word_timings)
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
            intervals = _estimate_intervals(line.start_ms, line.end_ms, weights)

        for (first, last), (start_ms, end_ms) in zip(spans, intervals, strict=True):
            start = 0 if first == 0 else words[first][0]
            end = len(line.text) if last == len(words) - 1 else words[last][1]
            yield start_ms, end_ms, line.text[start:end]


def build_ass(spec: RenderSpec) -> str:
    """Собрать ASS с появлением слов в коротких фразах."""
    validate_spec(spec)

    rows = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {FRAME_WIDTH}",
        f"PlayResY: {FRAME_HEIGHT}",
        "WrapStyle: 2",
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
    for start_ms, end_ms, phrase in _timed_phrases(spec):
        start = format_timestamp(start_ms)
        end = format_timestamp(end_ms)
        override = ""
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
