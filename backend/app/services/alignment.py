"""Suggest song timings without persisting the result over the current draft."""

import logging
from threading import Lock
from uuid import UUID

from fastapi import HTTPException

from app.config import get_settings
from app.schemas.projects import AutoTimingsResponse, LyricLine, LyricsUpdate, WordTiming
from app.services.audio import get_audio_path
from app.services.projects import load_project
from renderer.future.alignment import LyricsAudioMismatch, align_lyrics

logger = logging.getLogger(__name__)
inference_lock = Lock()


def suggest_timings(
    project_id: UUID,
    owner_session_hash: str,
    payload: LyricsUpdate,
) -> AutoTimingsResponse:
    audio = get_audio_path(project_id, owner_session_hash)
    if not payload.lines:
        raise HTTPException(
            status_code=422,
            detail={"code": "VALIDATION_ERROR", "message": "Введите текст песни", "field": "lines"},
        )
    project = load_project(project_id, owner_session_hash)
    if not inference_lock.acquire(blocking=False):
        raise HTTPException(
            status_code=429,
            detail={
                "code": "AUTO_TIMINGS_BUSY",
                "message": "Автотайминги заняты. Повторите позже.",
            },
        )
    try:
        aligned = align_lyrics(
            audio,
            [line.text for line in payload.lines],
            get_settings().gigaam_model_dir,
        )
    except LyricsAudioMismatch as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "LYRICS_AUDIO_MISMATCH", "message": "Текст не совпадает с аудио"},
        ) from exc
    except (ImportError, OSError, RuntimeError) as exc:
        logger.exception("Could not run GigaAM alignment for project %s", project_id)
        raise HTTPException(
            status_code=503,
            detail={
                "code": "AUTO_TIMINGS_UNAVAILABLE",
                "message": "Автотайминги сейчас недоступны",
            },
        ) from exc
    finally:
        inference_lock.release()

    lines = [
        LyricLine(
            id=original.id,
            text=original.text,
            start_ms=line.start_ms,
            end_ms=line.end_ms,
            word_timings=[
                WordTiming(start_ms=word.start_ms, end_ms=word.end_ms)
                for word in line.word_timings or ()
            ],
        )
        for original, line in zip(payload.lines, aligned, strict=True)
    ]
    # FFmpeg decoding and ffprobe can differ by one rounding step at the audio boundary.
    if project.duration_ms is not None and any(
        line.end_ms is not None and line.end_ms > project.duration_ms for line in lines
    ):
        raise HTTPException(
            status_code=422,
            detail={"code": "LYRICS_AUDIO_MISMATCH", "message": "Текст не совпадает с аудио"},
        )
    return AutoTimingsResponse(lines=lines)
