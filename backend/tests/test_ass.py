import pytest

from renderer.ass import build_ass, escape_text, format_timestamp, wrap_text
from renderer.models import LyricLine, RenderSpec, WordTiming
from renderer.validation import RenderValidationError, timing_words


def test_wrap_preserves_short_text_and_explicit_breaks():
    assert wrap_text("Привет, 123\r\n\nмир", 500, 32) == "Привет, 123\n\nмир"


def test_wrap_prefers_words():
    assert wrap_text("слово слово", 120, 32) == "слово\nслово"


def test_wrap_measures_glyphs():
    assert wrap_text("iiii", 50, 32) == "iiii"
    assert wrap_text("ШШШШ", 50, 32) == "Ш\nШ\nШ\nШ"


def test_wrap_long_word_within_frame():
    text = "Ж" * 120
    lines = wrap_text(text, 10000, 48).splitlines()
    assert len(lines) > 1
    assert "".join(lines) == text
    assert all(len(line) <= 11 for line in lines)


@pytest.mark.parametrize(("text", "width"), [("Ж", 1), ("строка\n" * 40, 500)])
def test_wrap_reports_overflow(text, width):
    with pytest.raises(ValueError, match="не помещается"):
        wrap_text(text, width, 32)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Привет, мир!", "Привет, мир!"),
        ('Он сказал: "Привет"', 'Он сказал: "Привет"'),
        ("", ""),
        ("  два  слова  ", "  два  слова  "),
        ("{припев}", r"\{припев\}"),
        (r"{\b1}Привет", "\\{\\\u2060b1\\}Привет"),
        (r"Это \N обычный текст", "Это \\\u2060N обычный текст"),
        ("Первая строка\nВторая строка", r"Первая строка\NВторая строка"),
        ("а\r\nб\rв", r"а\Nб\Nв"),
    ],
)
def test_escape_text(text, expected):
    assert escape_text(text) == expected


@pytest.mark.parametrize("value", [None, 123])
def test_escape_text_rejects_non_string(value):
    with pytest.raises(TypeError):
        escape_text(value)


@pytest.mark.parametrize(
    ("milliseconds", "expected"),
    [
        (0, "0:00:00.00"),
        (99, "0:00:00.09"),
        (100, "0:00:00.10"),
        (999, "0:00:00.99"),
        (1000, "0:00:01.00"),
        (59999, "0:00:59.99"),
        (60000, "0:01:00.00"),
        (3600000, "1:00:00.00"),
    ],
)
def test_format_timestamp(milliseconds, expected):
    """Проверить формат и отбрасывание остатка миллисекунд."""
    assert format_timestamp(milliseconds) == expected


def test_rejects_negative_time():
    """Отрицательное время недопустимо."""
    with pytest.raises(ValueError):
        format_timestamp(-1)


@pytest.mark.parametrize("value", [1.5, "1000", True, None])
def test_rejects_wrong_type(value):
    """Принимать только целое число, включая запрет bool."""
    with pytest.raises(TypeError):
        format_timestamp(value)


def test_preserves_minimum_interval():
    """После преобразования интервал 100 мс остаётся длиной 100 мс."""
    assert format_timestamp(1001) == "0:00:01.00"
    assert format_timestamp(1101) == "0:00:01.10"


@pytest.mark.parametrize("render_style", ["classic", "brat"])
def test_build_ass_header_and_style(render_style):
    spec = RenderSpec(render_style, 5000, (LyricLine("1", "Привет", 0, 1000),))
    rows = build_ass(spec).splitlines()

    assert rows[:5] == [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 720",
        "PlayResY: 1280",
        "WrapStyle: 2",
    ]
    index = rows.index("[V4+ Styles]")
    fields = rows[index + 1].removeprefix("Format: ").split(", ")
    values = rows[index + 2].removeprefix("Style: ").split(",")
    style = dict(zip(fields, values, strict=True))
    assert style["Name"] == "Default"
    assert style["Fontname"] == "DejaVu Sans"
    assert style["Fontsize"] == "64"
    assert style["PrimaryColour"] == "&H00FFFFFF"
    assert style["Bold"] == "-1"
    assert style["Alignment"] == "5"
    assert (style["MarginL"], style["MarginR"], style["MarginV"]) == ("64", "64", "36")
    assert rows[rows.index("[Events]") + 1] == (
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"
    )


def test_build_ass_adjacent_lines_and_pause():
    spec = RenderSpec(
        "classic",
        5000,
        (
            LyricLine("1", "Раз", 0, 1234),
            LyricLine("2", "Два", 1234, 2500),
            LyricLine("3", "Три, четыре", 3000, 5000),
        ),
    )
    events = [row for row in build_ass(spec).splitlines() if row.startswith("Dialogue:")]
    assert events == [
        "Dialogue: 0,0:00:00.00,0:00:01.23,Default,,0,0,0,,Раз",
        "Dialogue: 0,0:00:01.23,0:00:02.50,Default,,0,0,0,,Два",
        "Dialogue: 0,0:00:03.00,0:00:03.66,Default,,0,0,0,,Три,",
        "Dialogue: 0,0:00:03.66,0:00:05.00,Default,,0,0,0,,Три, четыре",
    ]


def test_build_ass_wraps_and_escapes_a_complete_phrase():
    word = "Ж" * 6
    raw_text = word + " " + word + "\n" + r"{\b1}\N"
    spec = RenderSpec("classic", 5000, (LyricLine("1", raw_text, 1000, 2500),))
    rows = build_ass(spec).splitlines()
    events = rows[rows.index("[Events]") + 2 :]
    assert len(events) == 3
    assert events[-1].split(",", 9)[-1] == (
        word + r"\N" + word + r"\N" + "\\{\\\u2060b1\\}\\\u2060N"
    )


def test_build_ass_splits_words_inside_the_original_interval():
    line = LyricLine("1", "Раз, два\nтри четыре.  Пять шесть семь!", 1000, 4000)
    ass = build_ass(RenderSpec("classic", 5000, (line,)))
    events = [row for row in ass.splitlines() if row.startswith("Dialogue:")]

    assert events == [
        "Dialogue: 0,0:00:01.00,0:00:01.30,Default,,0,0,0,,Раз,",
        "Dialogue: 0,0:00:01.30,0:00:01.63,Default,,0,0,0,,Раз, два",
        r"Dialogue: 0,0:00:01.63,0:00:01.96,Default,,0,0,0,,Раз, два\Nтри",
        "Dialogue: 0,0:00:01.96,0:00:02.60,Default,,0,0,0,,четыре.",
        "Dialogue: 0,0:00:02.60,0:00:03.03,Default,,0,0,0,,четыре.  Пять",
        "Dialogue: 0,0:00:03.03,0:00:03.56,Default,,0,0,0,,шесть",
        "Dialogue: 0,0:00:03.56,0:00:04.00,Default,,0,0,0,,шесть семь!",
    ]


def test_build_ass_reserves_one_frame_per_phrase():
    line = LyricLine("1", "а б в г д е ж з и", 1010, 1110)
    spec = RenderSpec("classic", 5000, (line,))
    events = [row for row in build_ass(spec).splitlines() if row.startswith("Dialogue:")]
    assert [row.split(",")[1:3] for row in events] == [
        ["0:00:01.01", "0:00:01.06"],
        ["0:00:01.06", "0:00:01.10"],
        ["0:00:01.10", "0:00:01.11"],
    ]

    too_fast = LyricLine("1", line.text + " к", 1010, 1110)
    with pytest.raises(RenderValidationError, match="Увеличьте интервал") as error:
        build_ass(RenderSpec("classic", 5000, (too_fast,)))
    assert error.value.field == "lines[0].end_ms"


def test_build_ass_rejects_invalid_spec():
    spec = RenderSpec("classic", 5000, (LyricLine("1", "За пределами", 4000, 6000),))
    with pytest.raises(RenderValidationError) as error:
        build_ass(spec)
    assert error.value.field == "lines[0].end_ms"


def test_build_ass_fits_dense_text_without_changing_short_lines():
    text = "Ж" * 120
    lines = (LyricLine("wide", text, 0, 2500), LyricLine("short", "Привет", 2500, 5000))
    ass = build_ass(RenderSpec("classic", 5000, lines))
    events = [row for row in ass.splitlines() if row.startswith("Dialogue:")]

    timed_text = events[0].split(",", 9)[-1]
    assert timed_text.startswith(r"{\fs48}")
    assert timed_text.removeprefix(r"{\fs48}").replace(r"\N", "") == text
    assert events[1].endswith(",,Привет")


def test_build_ass_preserves_dense_legacy_text_across_phrases():
    text = "Ж" * 91 + "\n" + "a\n" * 11 + "a"
    spec = RenderSpec("brat", 5000, (LyricLine("1", text, 0, 1000),))
    events = [
        row.split(",", 9)[-1] for row in build_ass(spec).splitlines() if row.startswith("Dialogue:")
    ]
    assert len(events) == 13
    completed_phrases = [events[index] for index in (2, 5, 8, 10, 12)]
    assert "".join(completed_phrases).replace(r"\N", "") == text.replace("\n", "")


def test_timing_words_keeps_standalone_punctuation_in_its_phrase():
    text = "  « Раз  — два !  "
    assert [text[start:end] for start, end in timing_words(text)] == ["« Раз  —", "два !"]
    assert timing_words(" … ! ") == [(1, 4)]


def test_build_ass_uses_manual_word_times_without_line_bounds():
    line = LyricLine(
        "1",
        "Раз — два три четыре",
        word_timings=(
            WordTiming(200, 400),
            WordTiming(600, 800),
            WordTiming(800, 840),
            WordTiming(840, 1000),
        ),
    )
    ass = build_ass(RenderSpec("classic", 5000, (line,)))
    assert [row for row in ass.splitlines() if row.startswith("Dialogue:")] == [
        "Dialogue: 0,0:00:00.20,0:00:00.40,Default,,0,0,0,,Раз —",
        "Dialogue: 0,0:00:00.60,0:00:00.80,Default,,0,0,0,,Раз — два",
        "Dialogue: 0,0:00:00.80,0:00:00.84,Default,,0,0,0,,три",
        "Dialogue: 0,0:00:00.84,0:00:01.00,Default,,0,0,0,,три четыре",
    ]


@pytest.mark.parametrize(
    ("timings", "field"),
    [
        ((WordTiming(0, 100),), "word_timings"),
        ((WordTiming(0, 100), WordTiming()), "word_timings[1].start_ms"),
        ((WordTiming(0, 100), WordTiming(90, 200)), "word_timings[1].start_ms"),
        ((WordTiming(0, 100), WordTiming(100, 139)), "word_timings[1].end_ms"),
        ((WordTiming(0, 100), WordTiming(100, 1001)), "word_timings[1].end_ms"),
    ],
)
def test_build_ass_rejects_invalid_manual_word_timings(timings, field):
    line = LyricLine("1", "Раз два", 0, 1000, timings)
    with pytest.raises(RenderValidationError) as error:
        build_ass(RenderSpec("classic", 5000, (line,)))
    assert error.value.field == f"lines[0].{field}"


def test_build_ass_estimates_timings_when_all_word_fields_are_empty():
    legacy = LyricLine("1", "Раз два", 0, 1000)
    draft = LyricLine("1", legacy.text, 0, 1000, (WordTiming(), WordTiming()))
    assert build_ass(RenderSpec("classic", 5000, (legacy,))) == build_ass(
        RenderSpec("classic", 5000, (draft,))
    )
