from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from redis.exceptions import ConnectionError as RedisConnectionError

from app.services import renders


def test_enqueue_rq_job_propagates_redis_error(monkeypatch):
    job_id = uuid4()

    class BrokenQueue:
        def __init__(self, *args, **kwargs):
            pass

        def enqueue_call(self, *args, **kwargs):
            raise RedisConnectionError("Redis is unavailable")

    monkeypatch.setattr(renders.Redis, "from_url", lambda *args, **kwargs: object())
    monkeypatch.setattr(renders, "Queue", BrokenQueue)

    with pytest.raises(RedisConnectionError):
        renders._enqueue_rq_job(job_id)


def _fake_db(job=None, project=None):
    class FakeDB:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, model, record_id):
            if model is renders.RenderJobRecord:
                return job
            if model is renders.ProjectRecord:
                return project
            return None

    return FakeDB()


def test_load_job_returns_owned_job(monkeypatch):
    job_id = uuid4()
    project_id = uuid4()
    job = SimpleNamespace(
        id=job_id,
        project_id=project_id,
        status="succeeded",
        error_code=None,
        error_message=None,
    )
    project = SimpleNamespace(owner_session_hash="owner-hash")

    monkeypatch.setattr(renders, "new_session", lambda: _fake_db(job=job, project=project))

    result = renders.load_job(job_id, "owner-hash")

    assert result.id == job_id
    assert result.project_id == project_id
    assert result.status == "succeeded"
    assert result.video_url == f"/api/v1/jobs/{job_id}/video"
    assert result.error is None


@pytest.mark.parametrize("status", ["queued", "running", "failed"])
def test_load_job_has_no_video_url_when_not_succeeded(monkeypatch, status):
    job_id = uuid4()
    job = SimpleNamespace(
        id=job_id,
        project_id=uuid4(),
        status=status,
        error_code=None,
        error_message=None,
    )
    project = SimpleNamespace(owner_session_hash="owner-hash")

    monkeypatch.setattr(
        renders,
        "new_session",
        lambda: _fake_db(job=job, project=project),
    )

    result = renders.load_job(job_id, "owner-hash")

    assert result.status == status
    assert result.video_url is None


def test_load_job_hides_job_from_other_owner(monkeypatch):
    job_id = uuid4()
    job = SimpleNamespace(id=job_id, project_id=uuid4())
    project = SimpleNamespace(owner_session_hash="another-owner")

    monkeypatch.setattr(renders, "new_session", lambda: _fake_db(job=job, project=project))

    with pytest.raises(HTTPException) as exc:
        renders.load_job(job_id, "owner-hash")

    assert exc.value.status_code == 404


def test_load_job_returns_404_when_job_missing(monkeypatch):
    monkeypatch.setattr(renders, "new_session", lambda: _fake_db())

    with pytest.raises(HTTPException) as exc:
        renders.load_job(uuid4(), "owner-hash")

    assert exc.value.status_code == 404


def test_reconcile_keeps_active_rq_job(monkeypatch):
    job = SimpleNamespace(
        id=str(uuid4()),
        status="running",
        error_code=None,
        error_message=None,
        finished_at=None,
    )

    class FakeDB:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def scalars(self, statement):
            return [job]

        def commit(self):
            raise AssertionError("Should not commit when job is active")

    class FakeRQJob:
        def get_status(self, refresh=True):
            return "started"

    class FakeQueue:
        def __init__(self, *args, **kwargs):
            pass

        def fetch_job(self, job_id):
            return FakeRQJob()

    class FakeRedis:
        def ping(self):
            return True

    monkeypatch.setattr(renders, "new_session", lambda: FakeDB())
    monkeypatch.setattr(renders.Redis, "from_url", lambda *args, **kwargs: FakeRedis())
    monkeypatch.setattr(renders, "Queue", FakeQueue)

    assert renders.reconcile_interrupted_jobs() == 0
    assert job.status == "running"


def test_reconcile_marks_missing_rq_job_failed(monkeypatch):
    job = SimpleNamespace(
        id=str(uuid4()),
        status="queued",
        error_code=None,
        error_message=None,
        finished_at=None,
    )

    class FakeDB:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def scalars(self, statement):
            return [job]

        def commit(self):
            pass

    class FakeQueue:
        def __init__(self, *args, **kwargs):
            pass

        def fetch_job(self, job_id):
            return None

    class FakeRedis:
        def ping(self):
            return True

    monkeypatch.setattr(renders, "new_session", lambda: FakeDB())
    monkeypatch.setattr(renders.Redis, "from_url", lambda *args, **kwargs: FakeRedis())
    monkeypatch.setattr(renders, "Queue", FakeQueue)

    assert renders.reconcile_interrupted_jobs() == 1
    assert job.status == "failed"
    assert job.error_code == "WORKER_INTERRUPTED"


def test_enqueue_render_creates_job_and_enqueues_it(monkeypatch):
    project = SimpleNamespace(
        id=str(uuid4()),
        owner_session_hash="owner-hash",
        audio_path="/data/audio.mp3",
        duration_ms=5000,
        style="brat",
        revision=3,
        latest_job_id=None,
    )
    line = SimpleNamespace(
        id="line-1",
        text="Привет",
        start_ms=0,
        end_ms=2000,
        word_timings=None,
        position=0,
    )

    class FakeDB:
        added = None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def scalar(self, statement):
            return project

        def scalars(self, statement):
            return [line]

        def add(self, job):
            self.added = job

        def commit(self):
            pass

    db = FakeDB()
    enqueued = []

    monkeypatch.setattr(renders, "new_session", lambda: db)
    monkeypatch.setattr(renders, "validate_render_ready", lambda *args: None)
    monkeypatch.setattr(renders, "_enqueue_rq_job", lambda job_id: enqueued.append(job_id))

    result = renders.enqueue_render(uuid4(), "owner-hash")

    # Меняем проект и строку уже после создания задания
    project.audio_path = "/data/new-audio.mp3"
    project.revision = 4
    line.text = "Изменённый текст"

    # Snapshot должен сохранить значения на момент запуска
    assert db.added.snapshot["audio_path"] == "/data/audio.mp3"
    assert db.added.snapshot["revision"] == 3
    assert db.added.snapshot["lines"][0]["text"] == "Привет"

    assert result.job_id
    assert db.added.status == "queued"
    assert db.added.snapshot["audio_path"] == "/data/audio.mp3"
    assert db.added.snapshot["revision"] == 3
    assert db.added.snapshot["lines"][0]["text"] == "Привет"
    assert project.latest_job_id == str(result.job_id)
    assert enqueued == [result.job_id]


def test_enqueue_render_returns_409_when_active_job_exists(monkeypatch):
    project = SimpleNamespace(
        id=str(uuid4()),
        owner_session_hash="owner-hash",
        audio_path="/data/audio.mp3",
        duration_ms=5000,
        style="brat",
        revision=1,
        latest_job_id=None,
    )

    class FakeDB:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def scalar(self, statement):
            return project

        def scalars(self, statement):
            return []

        def add(self, job):
            pass

        def commit(self):
            raise renders.IntegrityError("statement", {}, Exception("duplicate"))

        def rollback(self):
            pass

    monkeypatch.setattr(renders, "new_session", FakeDB)
    monkeypatch.setattr(renders, "validate_render_ready", lambda *args: None)

    with pytest.raises(HTTPException) as exc:
        renders.enqueue_render(uuid4(), "owner-hash")

    assert exc.value.status_code == 409


def test_enqueue_render_marks_job_failed_when_queue_is_unavailable(monkeypatch):
    project = SimpleNamespace(
        id=str(uuid4()),
        owner_session_hash="owner-hash",
        audio_path="/data/audio.mp3",
        duration_ms=5000,
        style="brat",
        revision=1,
        latest_job_id=None,
    )
    line = SimpleNamespace(
        id="line-1",
        text="Привет",
        start_ms=0,
        end_ms=2000,
        word_timings=None,
        position=0,
    )

    class FakeDB:
        def __init__(self):
            self.job = None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def scalar(self, statement):
            return project

        def scalars(self, statement):
            return [line]

        def add(self, job):
            self.job = job

        def get(self, model, record_id):
            return self.job

        def commit(self):
            pass

    db = FakeDB()
    monkeypatch.setattr(renders, "new_session", lambda: db)
    monkeypatch.setattr(renders, "validate_render_ready", lambda *args: None)

    def fail_enqueue(job_id):
        raise RedisConnectionError("Redis is unavailable")

    monkeypatch.setattr(renders, "_enqueue_rq_job", fail_enqueue)
    monkeypatch.setattr(renders, "_rq_job_exists", lambda job_id: False)
    with pytest.raises(HTTPException) as exc:
        renders.enqueue_render(uuid4(), "owner-hash")

    assert exc.value.status_code == 503
    assert db.job.status == "failed"
    assert db.job.error_code == "QUEUE_UNAVAILABLE"
    assert db.job.finished_at is not None
