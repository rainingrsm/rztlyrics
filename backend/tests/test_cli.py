import json
from pathlib import Path

import pytest

from renderer import cli
from renderer.models import RenderResult

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"


@pytest.mark.parametrize("snapshot", ["{", "[]"])
def test_cli_rejects_malformed_snapshot(snapshot, tmp_path, monkeypatch, capsys):
    spec = tmp_path / "broken.json"
    spec.write_text(snapshot, encoding="utf-8")
    output = tmp_path / "result.mp4"
    monkeypatch.setattr(cli.sys, "argv", ["renderer.cli", str(spec), "audio.wav", str(output)])

    assert cli.main() == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Ошибка входных данных" in captured.err
    assert not output.exists()


def test_cli_uses_classic_when_style_is_missing(tmp_path, monkeypatch):
    payload = json.loads((FIXTURES / "render-spec.json").read_text(encoding="utf-8"))
    payload.pop("style")
    spec = tmp_path / "snapshot.json"
    spec.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(cli.sys, "argv", ["renderer.cli", str(spec), "audio.wav", "result.mp4"])

    def render(snapshot, _audio, output):
        assert snapshot.style == "classic"
        return RenderResult(output, snapshot.duration_ms, 720, 1280, 0)

    monkeypatch.setattr(cli, "render_video", render)

    assert cli.main() == 0


def test_cli_reports_ffmpeg_failure(tmp_path, monkeypatch, capsys):
    spec = FIXTURES / "render-spec.json"
    output = tmp_path / "result.mp4"
    monkeypatch.setattr(cli.sys, "argv", ["renderer.cli", str(spec), "audio.wav", str(output)])

    def fail_render(*args):
        raise cli.FFmpegError("FFmpeg не найден")

    monkeypatch.setattr(cli, "render_video", fail_render)

    assert cli.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "FFmpeg не найден" in captured.err
    assert not output.exists()
