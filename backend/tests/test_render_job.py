from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

from app.tasks import render_job


class FakeDB:
    def __init__(self, job):
        self.job = job

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, model, job_id):
        return self.job if str(self.job.id) == str(job_id) else None

    def execute(self, statement):
        # Имитируем атомарный UPDATE:
        # захватить можно только задачу со статусом queued.
        if self.job.status != "queued":
            return SimpleNamespace(rowcount=0)

        self.job.status = "running"
        self.job.started_at = datetime.now(timezone.utc)
        return SimpleNamespace(rowcount=1)

    def commit(self):
        pass

    def rollback(self):
        pass


def make_job(tmp_path):
    job_id = str(uuid4())
    audio_path = tmp_path / "audio.wav"

    return SimpleNamespace(
        id=job_id,
        status="queued",
        snapshot={
            "style": "brat",
            "duration_ms": 5000,
            "audio_path": str(audio_path),
            "lines": [
                {
                    "id": "line-1",
                    "text": "Текст",
                    "start_ms": 0,
                    "end_ms": 1000,
                    "word_timings": None,
                }
            ],
        },
        started_at=None,
        finished_at=None,
        output_path=None,
        error_code=None,
        error_message=None,
    )


def test_run_render_job_saves_successful_result(tmp_path, monkeypatch):
    job = make_job(tmp_path)
    monkeypatch.setattr(render_job, "new_session", lambda: FakeDB(job))
    monkeypatch.setattr(
        render_job,
        "get_settings",
        lambda: SimpleNamespace(data_dir=tmp_path),
    )

    def fake_render(spec, audio_path, output_path):
        output_path.write_bytes(b"fake mp4")
        return SimpleNamespace(path=output_path)

    monkeypatch.setattr(render_job, "render_video", fake_render)

    render_job.run_render_job(job.id)

    assert job.status == "succeeded"
    assert job.output_path == str(
        (tmp_path / "jobs" / job.id / "result.mp4").resolve()
    )
    assert Path(job.output_path).read_bytes() == b"fake mp4"
    assert job.error_code is None


def test_run_render_job_records_render_failure(tmp_path, monkeypatch):
    job = make_job(tmp_path)
    monkeypatch.setattr(render_job, "new_session", lambda: FakeDB(job))
    monkeypatch.setattr(
        render_job,
        "get_settings",
        lambda: SimpleNamespace(data_dir=tmp_path),
    )

    def failing_render(*args, **kwargs):
        raise RuntimeError("renderer failed")

    monkeypatch.setattr(render_job, "render_video", failing_render)

    import pytest

    with pytest.raises(RuntimeError, match="renderer failed"):
        render_job.run_render_job(job.id)

    assert job.status == "failed"
    assert job.error_code == "RENDER_FAILED"
    assert job.error_message == "Не удалось создать видео."

def test_run_render_job_does_not_render_twice(tmp_path, monkeypatch):
    job = make_job(tmp_path)
    monkeypatch.setattr(render_job, "new_session", lambda: FakeDB(job))
    monkeypatch.setattr(
        render_job,
        "get_settings",
        lambda: SimpleNamespace(data_dir=tmp_path),
    )

    render_calls = 0

    def fake_render(spec, audio_path, output_path):
        nonlocal render_calls
        render_calls += 1
        output_path.write_bytes(b"fake mp4")
        return SimpleNamespace(path=output_path)

    monkeypatch.setattr(render_job, "render_video", fake_render)

    render_job.run_render_job(job.id)
    render_job.run_render_job(job.id)

    assert job.status == "succeeded"
    assert render_calls == 1
