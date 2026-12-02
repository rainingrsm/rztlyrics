"""B2: выполнение задания рендера в RQ worker."""

from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID
from sqlalchemy import update
from app.config import get_settings
from app.db import new_session
from app.models.entities import RenderJobRecord
from renderer.models import LyricLine, RenderSpec, WordTiming
from renderer.render import render_video


def run_render_job(job_id: str) -> None:
       # Атомарно захватываем задачу: только один worker может сменить
    # queued -> running. Повторный вызов для любого другого статуса выйдет.
    with new_session() as db:
        claim = db.execute(
            update(RenderJobRecord)
            .where(
                RenderJobRecord.id == job_id,
                RenderJobRecord.status == "queued",
            )
            .values(
                status="running",
                started_at=datetime.now(timezone.utc),
            )
        )

        if claim.rowcount != 1:
            db.rollback()
            return

        db.commit()

        job = db.get(RenderJobRecord, job_id)
        if job is None:
            return

        snapshot = job.snapshot
    try:
        lines = tuple(
            LyricLine(
                id=line["id"],
                text=line["text"],
                start_ms=line.get("start_ms"),
                end_ms=line.get("end_ms"),
                word_timings=(
                    tuple(
                        WordTiming(
                            start_ms=word.get("start_ms"),
                            end_ms=word.get("end_ms"),
                        )
                        for word in line["word_timings"]
                    )
                    if line.get("word_timings") is not None
                    else None
                ),
            )
            for line in snapshot["lines"]
        )

        spec = RenderSpec(
            style=snapshot["style"],
            duration_ms=snapshot["duration_ms"],
            lines=lines,
        )

        data_dir = get_settings().data_dir.resolve()
        output_dir = data_dir / "jobs" / str(UUID(job_id))
        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "result.mp4"
        audio_path = Path(snapshot["audio_path"]).resolve()

        result = render_video(spec, audio_path, output_path)

        # Проверяем, что renderer вернул ожидаемый файл внутри DATA_DIR.
        published_path = result.path.resolve()
        if published_path != output_path.resolve() or not published_path.is_relative_to(data_dir):
            raise RuntimeError("Renderer returned an unexpected output path")

        with new_session() as db:
            job = db.get(RenderJobRecord, job_id)
            if job is not None:
                job.status = "succeeded"
                job.output_path = str(published_path)
                job.finished_at = datetime.now(timezone.utc)
                job.error_code = None
                job.error_message = None
                db.commit()

    except Exception:
        with new_session() as db:
            job = db.get(RenderJobRecord, job_id)
            if job is not None:
                job.status = "failed"
                job.error_code = "RENDER_FAILED"
                job.error_message = "Не удалось создать видео."
                job.finished_at = datetime.now(timezone.utc)
                db.commit()
        raise
