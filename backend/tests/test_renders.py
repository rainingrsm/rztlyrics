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

    monkeypatch.setattr(
        renders, "new_session", lambda: _fake_db(job=job, project=project)
    )

    result = renders.load_job(job_id, "owner-hash")

    assert result.id == job_id
    assert result.project_id == project_id
    assert result.status == "succeeded"
    assert result.video_url == f"/api/v1/jobs/{job_id}/video"
    assert result.error is None


def test_load_job_hides_job_from_other_owner(monkeypatch):
    job_id = uuid4()
    job = SimpleNamespace(id=job_id, project_id=uuid4())
    project = SimpleNamespace(owner_session_hash="another-owner")

    monkeypatch.setattr(
        renders, "new_session", lambda: _fake_db(job=job, project=project)
    )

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
