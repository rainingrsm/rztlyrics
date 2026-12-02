from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from app.services import cleanup


def test_safe_data_path_accepts_path_inside_data_dir(tmp_path):
    path = tmp_path / "projects" / "audio.mp3"

    result = cleanup._safe_data_path(str(path), tmp_path)

    assert result == path.resolve()


def test_safe_data_path_rejects_path_outside_data_dir(tmp_path):
    outside = tmp_path.parent / "outside.mp4"

    result = cleanup._safe_data_path(str(outside), tmp_path)

    assert result is None


def test_cleanup_dry_run_counts_expired_project_without_deleting(
    monkeypatch, tmp_path
):
    project = SimpleNamespace(
        id=uuid4(),
        updated_at=datetime.now(timezone.utc) - timedelta(days=2),
        audio_path=str(tmp_path / "audio.mp3"),
    )

    class FakeDB:
        def __init__(self):
            self.calls = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def scalars(self, statement):
            self.calls += 1
            rows = [project] if self.calls == 1 else []
            return SimpleNamespace(all=lambda: rows)

    monkeypatch.setattr(
        cleanup, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path)
    )
    monkeypatch.setattr(cleanup, "new_session", FakeDB)

    assert cleanup.cleanup_expired_projects(dry_run=True) == 1


def test_cleanup_skips_project_with_active_job(monkeypatch, tmp_path):
    project = SimpleNamespace(
        id=uuid4(),
        updated_at=datetime.now(timezone.utc) - timedelta(days=2),
        audio_path=None,
    )
    active_job = SimpleNamespace(status="running", output_path=None)

    class FakeDB:
        def __init__(self):
            self.calls = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def scalars(self, statement):
            self.calls += 1
            rows = [project] if self.calls == 1 else [active_job]
            return SimpleNamespace(all=lambda: rows)

    monkeypatch.setattr(
        cleanup, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path)
    )
    monkeypatch.setattr(cleanup, "new_session", FakeDB)

    assert cleanup.cleanup_expired_projects(dry_run=True) == 0
