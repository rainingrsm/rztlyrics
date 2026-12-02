"""Пословная привязка готового текста к аудио с GigaAM-v4 CTC."""

import re
import sys
from difflib import SequenceMatcher
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from threading import Lock

from renderer.models import LyricLine, WordTiming
from renderer.validation import MIN_WORD_DURATION_MS, timing_words

_SCORE_THRESHOLD = 0.25
_MIN_STRONG_SHARE = 0.65
_MIN_ANCHOR_SHARE = 0.35
_ANCHOR_TOLERANCE_MS = 200
_MODEL_LOCK = Lock()


class LyricsAudioMismatch(ValueError):
    """В аудио мало акустических совпадений с введённым текстом."""


@lru_cache(maxsize=1)
def _load_model(model_path: Path):
    import torch
    from safetensors.torch import load_file

    source = model_path / "modeling_gigaam.py"
    module_name = f"_rztlyrics_gigaam_{hash(model_path):x}"
    spec = spec_from_file_location(module_name, source)
    if spec is None or spec.loader is None:
        raise RuntimeError("Не найден код модели GigaAM.")
    module = module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
        config = module.GigaAMConfig.from_pretrained(str(model_path), local_files_only=True)
        model = module.GigaAMModel(config).eval()
        parameters = dict(model.named_parameters())
        loaded = model.load_state_dict(
            load_file(str(model_path / "model.safetensors")), strict=False
        )
        if loaded.unexpected_keys or parameters.keys() & loaded.missing_keys:
            raise RuntimeError("Веса GigaAM не соответствуют конфигурации модели.")
    finally:
        sys.modules.pop(module_name, None)
    torch.set_num_threads(min(torch.get_num_threads(), 8))
    return module, model.model


def _acoustic_text(text: str) -> str:
    text = text.casefold().replace("ё", "е").replace("’", "'")
    return re.sub(r"[^a-zа-я']+", " ", text).strip(" '")


def _ctc_path(log_probs, labels: list[int], blank: int):
    import numpy as np

    if len(labels) + sum(a == b for a, b in zip(labels, labels[1:])) > len(log_probs):
        raise LyricsAudioMismatch

    states = np.full(2 * len(labels) + 1, blank, dtype=np.int64)
    states[1::2] = labels
    skip = (states[2:] != states[:-2]) & (states[2:] != blank)
    previous = np.full(len(states), -np.inf)
    previous[0] = 0
    moves = np.empty((len(log_probs), len(states)), dtype=np.uint8)
    candidates = np.full((3, len(states)), -np.inf)
    # CTC allows skipping a blank only between two different labels.
    for frame, probabilities in enumerate(log_probs):
        candidates[0] = previous
        candidates[1, 1:] = previous[:-1]
        candidates[2, 2:] = np.where(skip, previous[:-2], -np.inf)
        moves[frame] = candidates.argmax(axis=0)
        previous = candidates.max(axis=0) + probabilities[states]

    state = len(states) - 2 + previous[-2:].argmax()
    if not np.isfinite(previous[state]):
        raise LyricsAudioMismatch
    path = np.empty(len(log_probs), dtype=np.int64)
    for frame in range(len(log_probs) - 1, -1, -1):
        path[frame] = state
        state -= int(moves[frame, state])
    return path


def _has_enough_anchors(log_probs, vocabulary, blank, words, timings, frame_ms) -> bool:
    import numpy as np

    greedy = log_probs.argmax(axis=1)
    first = np.r_[True, greedy[1:] != greedy[:-1]] & (greedy != blank)
    frames = np.flatnonzero(first)
    decoded = "".join(vocabulary[token] for token in greedy[first])
    matches = list(re.finditer(r"\S+", decoded))
    matcher = SequenceMatcher(
        None, words, [_acoustic_text(match.group()) for match in matches], autojunk=False
    )
    anchored = sum(
        abs(timings[i + offset].start_ms - frames[matches[j + offset].start()] * frame_ms)
        <= _ANCHOR_TOLERANCE_MS
        for i, j, count in matcher.get_matching_blocks()
        for offset in range(count)
    )
    return anchored / len(words) >= _MIN_ANCHOR_SHARE


def _word_timings(log_probs, words: list[str], vocabulary, blank, duration_ms: int):
    import numpy as np

    characters = {char: token for token, char in enumerate(vocabulary)}
    transcript = " ".join(words)
    labels = [characters[char] for char in transcript]
    path = _ctc_path(log_probs, labels, blank)
    selected = path % 2 == 1
    indices = (path[selected] - 1) // 2
    spans = np.split(np.flatnonzero(selected), np.flatnonzero(np.diff(indices)) + 1)
    frame_ms = duration_ms / len(log_probs)

    timings = []
    strong = 0
    offset = 0
    for word in words:
        end = offset + len(word)
        scores = [
            log_probs[spans[i], labels[i]].max() for i in range(offset, end) if transcript[i] != " "
        ]
        strong += np.exp(np.mean(scores)) >= _SCORE_THRESHOLD
        start_ms = min(round(spans[offset][0] * frame_ms), duration_ms - MIN_WORD_DURATION_MS)
        end_ms = max(round((spans[end - 1][-1] + 1) * frame_ms), start_ms + MIN_WORD_DURATION_MS)
        if timings and start_ms < timings[-1].end_ms:
            raise LyricsAudioMismatch
        timings.append(WordTiming(start_ms, end_ms))
        offset = end + 1

    # A forced path always assigns frames. Require additional evidence for acceptance.
    if strong / len(words) < _MIN_STRONG_SHARE or (
        len(words) >= 5
        and not _has_enough_anchors(log_probs, vocabulary, blank, words, timings, frame_ms)
    ):
        raise LyricsAudioMismatch
    return timings


def align_lyrics(audio_path: Path, lines: list[str], model_path: Path) -> tuple[LyricLine, ...]:
    """Вернуть предлагаемые тайминги без изменения введённого текста."""
    groups = [
        [_acoustic_text(line[start:end]) for start, end in timing_words(line)] for line in lines
    ]
    if not groups or any(not group or not all(group) for group in groups):
        raise LyricsAudioMismatch

    import torch

    with _MODEL_LOCK, torch.inference_mode():
        module, model = _load_model(model_path.resolve())
        audio = module.load_audio(str(audio_path.resolve()))
        duration_ms = round(len(audio) * 1000 / module.SAMPLE_RATE)
        if duration_ms < MIN_WORD_DURATION_MS:
            raise LyricsAudioMismatch
        encoded, lengths = model(audio[None], torch.tensor([len(audio)]))
        length = int(lengths[0])
        emissions = model.heads["raw"](encoded)[0, :length].numpy()
        decoding = model.decodings["raw"]

    words = [word for group in groups for word in group]
    timings = _word_timings(
        emissions, words, decoding.tokenizer.vocab, decoding.blank_id, duration_ms
    )
    result = []
    offset = 0
    for index, (text, group) in enumerate(zip(lines, groups, strict=True), 1):
        words = tuple(timings[offset : offset + len(group)])
        result.append(LyricLine(str(index), text, words[0].start_ms, words[-1].end_ms, words))
        offset += len(group)
    return tuple(result)
