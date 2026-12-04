"""A2: неизменяемый контракт renderer, согласуемый с B1/B2."""

from dataclasses import dataclass
from pathlib import Path

DEFAULT_RENDER_STYLE = "classic"


@dataclass(frozen=True)
class WordTiming:
    """Начало и конец слова в миллисекундах от начала аудио."""

    start_ms: int | None = None
    end_ms: int | None = None


@dataclass(frozen=True)
class LyricLine:
    """Строка с общим интервалом или интервалами отдельных слов."""

    id: str
    text: str
    start_ms: int | None = None
    end_ms: int | None = None
    word_timings: tuple[WordTiming, ...] | None = None

    @property
    def has_word_timings(self) -> bool:
        return any(
            word.start_ms is not None or word.end_ms is not None for word in self.word_timings or ()
        )


@dataclass(frozen=True)
class RenderSpec:
    """Снимок задания: правка проекта после запуска не меняет эти данные."""

    style: str
    duration_ms: int
    lines: tuple[LyricLine, ...]


@dataclass(frozen=True)
class RenderResult:
    """Проверенный итог для worker; путь внутренний, API не отдаёт его клиенту."""

    path: Path
    duration_ms: int
    width: int
    height: int
    elapsed_seconds: float
