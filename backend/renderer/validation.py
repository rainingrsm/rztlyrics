"""A2: общие ограничения ручного сценария; проверяются до запуска FFmpeg."""

import re

from renderer.models import DEFAULT_RENDER_STYLE, LyricLine, RenderSpec, WordTiming

MIN_DURATION_MS = 5_000
MAX_DURATION_MS = 60_000
MAX_AUDIO_BYTES = 20 * 1024 * 1024
MAX_LINES = 100
MAX_TEXT_LENGTH = 120
MAX_LINE_ID_LENGTH = 64
MIN_LINE_DURATION_MS = 100
MIN_WORD_DURATION_MS = 40


class RenderValidationError(ValueError):
    """Ожидаемая ошибка данных с полем для сообщения пользователю."""

    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field


def timing_words(text: str) -> list[tuple[int, int]]:
    """Вернуть границы слов вместе с примыкающей пунктуацией."""
    words = []
    leading = None
    for token in re.finditer(r"\S+", text):
        if any(character.isalnum() for character in token.group()):
            words.append((token.start() if leading is None else leading, token.end()))
            leading = None
        elif words:
            words[-1] = (words[-1][0], token.end())
        elif leading is None:
            leading = token.start()
    if leading is not None:
        words.append((leading, len(text.rstrip())))
    return words


def validate_line_timings(line: LyricLine, prefix: str) -> tuple[int, int]:
    """Проверить интервалы и вычислить отсутствующие границы пословной строки."""
    start, end = line.start_ms, line.end_ms
    for field, value in (("start_ms", start), ("end_ms", end)):
        if value is not None and (type(value) is not int or value < 0):
            raise RenderValidationError(
                f"{prefix}.{field}", "Время задаётся целыми неотрицательными мс."
            )
    timings = line.word_timings
    if timings is not None and (
        not isinstance(timings, (tuple, list))
        or any(not isinstance(word, WordTiming) for word in timings)
    ):
        raise RenderValidationError(f"{prefix}.word_timings", "Нужен список интервалов слов.")

    if timings and line.has_word_timings:
        if len(timings) != len(timing_words(line.text)):
            raise RenderValidationError(
                f"{prefix}.word_timings", "Число интервалов должно совпадать с числом слов."
            )
        previous_end = start or 0
        for index, timing in enumerate(timings):
            field = f"{prefix}.word_timings[{index}]"
            word_start, word_end = timing.start_ms, timing.end_ms
            if type(word_start) is not int or word_start < 0:
                raise RenderValidationError(
                    f"{field}.start_ms", "Укажите начало слова в целых неотрицательных мс."
                )
            if type(word_end) is not int or word_end < 0:
                raise RenderValidationError(
                    f"{field}.end_ms", "Укажите конец слова в целых неотрицательных мс."
                )
            if word_end - word_start < MIN_WORD_DURATION_MS:
                raise RenderValidationError(
                    f"{field}.end_ms", f"Интервал слова должен быть от {MIN_WORD_DURATION_MS} мс."
                )
            if word_start < previous_end:
                raise RenderValidationError(
                    f"{field}.start_ms", "Слова должны идти по порядку в пределах строки."
                )
            if end is not None and word_end > end:
                raise RenderValidationError(f"{field}.end_ms", "Слово выходит за конец строки.")
            previous_end = word_end
        return (
            start if start is not None else timings[0].start_ms,
            end if end is not None else previous_end,
        )

    if start is None or end is None:
        field = "start_ms" if start is None else "end_ms"
        raise RenderValidationError(f"{prefix}.{field}", "Укажите начало и конец строки.")
    if end - start < MIN_LINE_DURATION_MS:
        raise RenderValidationError(f"{prefix}.end_ms", "Интервал должен быть не короче 100 мс.")
    return start, end


def validate_spec(spec: RenderSpec) -> None:
    """A2: проверить готовый снимок; при ошибке вернуть поле через исключение.

    Проверка реализована. B1 обязан также проверять черновик своим DTO.
    Здесь неизвестные времена, пустой список и пересечения запрещены.
    Интервалы полуоткрытые [start_ms, end_ms): смежные строки допустимы.
    """
    if spec.style not in (DEFAULT_RENDER_STYLE, "brat"):
        raise RenderValidationError("style", "В v0 поддерживается только классический стиль.")
    if type(spec.duration_ms) is not int or not (
        MIN_DURATION_MS <= spec.duration_ms <= MAX_DURATION_MS
    ):
        raise RenderValidationError("duration_ms", "Длительность должна быть от 5000 до 60000 мс.")
    if not 1 <= len(spec.lines) <= MAX_LINES:
        raise RenderValidationError("lines", "Нужно от 1 до 100 строк.")

    previous_end = 0
    identifiers: set[str] = set()
    for index, line in enumerate(spec.lines):
        prefix = f"lines[{index}]"
        if (
            not isinstance(line.id, str)
            or not line.id.strip()
            or len(line.id) > MAX_LINE_ID_LENGTH
            or line.id in identifiers
        ):
            raise RenderValidationError(
                f"{prefix}.id",
                "ID строки должен быть непустым, уникальным и не длиннее 64 символов.",
            )
        identifiers.add(line.id)
        if not isinstance(line.text, str) or not line.text.strip():
            raise RenderValidationError(f"{prefix}.text", "Строка не должна быть пустой.")
        if len(line.text) > MAX_TEXT_LENGTH:
            raise RenderValidationError(f"{prefix}.text", "В строке допускается до 120 символов.")
        start, end = validate_line_timings(line, prefix)
        if start < previous_end:
            raise RenderValidationError(
                f"{prefix}.start_ms", "Строки должны идти по времени без пересечений."
            )
        if end > spec.duration_ms:
            raise RenderValidationError(f"{prefix}.end_ms", "Строка выходит за длительность аудио.")
        previous_end = end
