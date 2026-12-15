import json
import subprocess
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from fastapi import HTTPException

from app import delivery, main
from app.domain import Candidate, TimedText, rank_candidates, story_strength
from app.editorial import personalize


def cut(path, start=0):
    return SimpleNamespace(title="Garden: Roses?", timeline=None, caption_overrides=None,
                           start_seconds=start, end_seconds=start+1, render_path=str(path),
                           status="rendered", quality_status="passed", is_current=True,
                           render_version=main.MIN_PLAYABLE_RENDER_VERSION)


def test_title_and_optional_feedback(tmp_path):
    assert delivery.stem("../CON") == "_CON"
    assert delivery.stem("¿Qué pasó?") == "¿Qué pasó"
    clip = cut(tmp_path / "clip.mp4")
    (tmp_path / "clip.mp4").touch()
    main.check_download(clip)
    assert clip.status == "rendered"
    clip.status, clip.quality_status = "approved", "not_checked"
    main.check_download(clip)
    clip.status = "rendered"
    for state in ("checking", "failed", "not_checked"):
        clip.quality_status = state
        with pytest.raises(HTTPException):
            main.check_download(clip)


async def test_zip_and_edits(tmp_path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"data")
    clip = cut(path)
    clip.caption_overrides = json.dumps({"1": "Winter sunlight protects garden roses."})
    clip.timeline = json.dumps([dict(start=0, end=1, skip=False), dict(start=1, end=2, skip=True)])
    cues = [SimpleNamespace(id=str(i+1), text="unwanted", start_seconds=i, end_seconds=i+1)
            for i in range(2)]
    result = delivery.package([clip, cut(path, 2)], cues, False)
    with ZipFile(result.path) as archive:
        assert archive.read("Garden Roses (2).mp4") == b"data"
        text = archive.read("Garden Roses.txt").decode()
        assert "sunlight" in text and "#Roses" in text and "unwanted" not in text
    await result.background()
    assert not result.path.exists()


async def test_join_audio_video(tmp_path):
    clips = []
    for i, color in enumerate(["red", "blue"]):
        path = tmp_path / f"{i}.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        f"color={color}:s=160x90:d=1", "-f", "lavfi", "-i", "sine=d=1",
                        "-c:v", "libx264", "-c:a", "aac", str(path)], check=True)
        clips.append(cut(path, i))
    result = delivery.package(clips[::-1], [], True)
    streams = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-of", "json", "-show_streams", result.path]))["streams"]
    assert {s["codec_type"] for s in streams} == {"video", "audio"}
    assert all(abs(float(s["duration"]) - 2) < 0.1 for s in streams)
    await result.background()


def test_follow_through_and_repeated_topics():
    question = "Why did we lose everything when the team was doing so well?"
    buildup = "Most of the company had spent weeks testing the same product."
    ending = "It turned out the price had doubled."
    cues = [TimedText(0, 10, question), TimedText(10, 34, buildup), TimedText(34, 44, ending)]
    assert rank_candidates(cues, 1)[0].end_seconds == 44
    assert story_strength(question)[0] < story_strength(question + " " + ending)[0]
    assert story_strength("Perdimos la tienda. Al final duplicamos los ingresos.")[0] > 0
    cues = [TimedText(i, i+1, line) for i, line in enumerate([buildup, buildup, ending])]
    candidates = [Candidate(str(i), i, i+1, .8, "") for i in range(3)]
    assert personalize(candidates, cues, [])[-1].title == "1"


async def test_direct_download_and_project_boundary(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    path = tmp_path / "render.mp4"
    path.write_bytes(b"test")
    clip = cut(path)
    clip.id = "inside"
    session = AsyncMock()
    session.scalar.return_value = clip
    response = await main.export_clip(clip.id, session)
    assert response.filename == "Garden Roses.mp4"
    project = SimpleNamespace(clips=[clip], deleted=False, transcript=[])
    monkeypatch.setattr(main, "load_project", AsyncMock(return_value=project))
    assert "Garden" in await main.deliver("test", "caption", clip.id, session)
    with pytest.raises(HTTPException):
        await main.deliver("test", "merge", "inside,outside", session)
    session.commit.assert_not_called()
    assert clip.status == "rendered"


def test_merged_caption():
    first, second = cut("a"), cut("b", 1)
    first.title = "Garden — Part 1"
    second.title = "Garden — Part 2"
    cues = [SimpleNamespace(id=str(i), text=text, start_seconds=i, end_seconds=i+1)
            for i, text in enumerate(["Water the roses every morning.",
                                      "Protect the leaves from frost."])]
    text = delivery.combined_caption([second, first], cues)
    assert text.startswith("Garden\n\nWater") and "frost" in text and "Part" not in text
