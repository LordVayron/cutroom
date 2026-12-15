import asyncio
import subprocess
from pathlib import Path

import pytest

from app import media
from app.domain import TimedText


@pytest.mark.asyncio
async def test_single_scenes_do_not_repeat_the_base_crop():
    report = {"scenes": [
        {"start": i, "end": i + 1, "composition": "single", "tiles": []}
        for i in range(4)
    ]}
    filters = await media._layout_framing(
        Path("unused.mp4"), 0, 4, media.PLATFORM_PROFILES["tiktok"], report, "auto", "0"
    )
    assert filters.count("scale=") == 1
    assert "overlay=" not in filters


def make_source(source):
    subprocess.run([
        "ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
        "testsrc2=size=320x180:rate=24:duration=2", "-f", "lavfi", "-i",
        "sine=frequency=440:duration=2", "-shortest", "-c:v", "libx264",
        "-c:a", "aac", str(source),
    ], check=True)


@pytest.mark.asyncio
async def test_real_ffmpeg_progress_and_reused_layout(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    make_source(source)
    events = []
    async def progress(stage, percent):
        events.append((stage, percent))
    def unexpected(*args):
        raise AssertionError("Layout must not be analyzed a second time")
    monkeypatch.setattr(media, "analyze_layout", unexpected)
    output = tmp_path / "clip.mp4"
    await media.render_vertical(
        source, output, 0, 2, [TimedText(0, 2, "A complete thought")],
        speaker_tracking=("0", 0),
        layout_report={"scenes": [{"start": 0, "end": 2, "composition": "single", "tiles": []}]},
        on_progress=progress,
    )
    assert output.stat().st_size > 0
    assert [stage for stage, _ in events][:3] == ["silence", "captions", "encoding"]
    assert any(stage == "encoding" and percent is not None for stage, percent in events)
    assert await media.probe_duration(output) == pytest.approx(2, abs=.15)


@pytest.mark.asyncio
async def test_interrupting_progress_reaps_ffmpeg(tmp_path, monkeypatch):
    from app.render_progress import RenderYield
    source = tmp_path / "source.mp4"
    make_source(source)
    real_exec = asyncio.create_subprocess_exec
    processes = []
    async def capture(*args, **kwargs):
        process = await real_exec(*args, **kwargs)
        processes.append(process)
        return process
    monkeypatch.setattr(media.asyncio, "create_subprocess_exec", capture)
    encoding_calls = 0
    async def interrupt(stage, percent):
        nonlocal encoding_calls
        if stage == "encoding":
            encoding_calls += 1
            if encoding_calls > 1:
                raise RenderYield()
    with pytest.raises(RenderYield):
        await media.render_vertical(source, tmp_path / "partial.mp4", 0, 2, [],
                                    speaker_focus="center", on_progress=interrupt)
    assert all(process.returncode is not None for process in processes)
