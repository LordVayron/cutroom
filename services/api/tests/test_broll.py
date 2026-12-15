import subprocess

import cv2
import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient

from app import broll, main
from app.domain import TimedText, TimedWord
from app.media import render_vertical


def test_matches_retained_words_and_limits_frequency():
    assets = [dict(id=str(i)*64, tags=tag, duration=7)
              for i, tag in enumerate(["garden", "garden flowers", "ocean"])]
    cues = [
        TimedText(10, 11, "Ocean"),
        TimedText(12, 17, "Garden flowers", (TimedWord(15, 16, "Garden"),
                                            TimedWord(16, 17, "flowers"))),
        TimedText(18, 19, "Ocean"),
        TimedText(29, 32, "Ocean"),
    ]
    picks = broll.plan(assets, cues, 10, [(0, 2), (4, 32)])
    assert picks == [(3, 2.6, broll.asset_path("1"*64)), (17, 2.6, broll.asset_path("2"*64))]
    assert not broll.plan(assets, cues, 10, [(0, 2), (7, 8)])
    assert not broll.plan(assets, [TimedText(1, 9, "Unrelated")], 0, [(0, 14)])


@pytest.mark.asyncio
async def test_library_and_render_with_brand_and_audio(tmp_path, monkeypatch):
    monkeypatch.setattr(broll.settings, "storage_path", tmp_path)
    for name, color, tone, duration in [("source", "red", 440, 8), ("asset", "blue", 880, 3)]:
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
            f"color={color}:s=180x320:d={duration}:r=20", "-f", "lavfi", "-i",
            f"sine=frequency={tone}:duration={duration}", "-c:v", "libx264", "-c:a", "aac",
            str(tmp_path / f"{name}.mp4"),
        ], check=True)
    async with AsyncClient(transport=ASGITransport(app=main.app), base_url="http://test") as api:
        fields = {"tags": "ocean waves", "license_note": "Original footage"}
        file = {"file": ("video.mp4", (tmp_path / "asset.mp4").read_bytes())}
        assert (await api.post("/api/broll", data=fields, files=file)).status_code == 422
        fields["confirmed"] = "true"
        created = await api.post("/api/broll", data=fields, files=file)
        assert created.status_code == 201, created.text
        key = created.json()["id"]
        assert (await api.get("/api/broll/" + key)).status_code == 200
        assert (await api.post("/api/broll", data=fields, files=file)).json()["id"] == key
        assert len((await api.get("/api/broll")).json()) == 1
        assert (await api.post("/api/projects", data={
            "cutaway_ids": "../source", "source_url": "https://example.com/video",
        })).status_code == 422
    broll.save_selection("project", broll.resolve_selection([key]))
    logo = tmp_path / "logo.png"
    cv2.imwrite(str(logo), np.full((20, 20, 3), [0, 255, 0], dtype=np.uint8))
    output = tmp_path / "out.mp4"
    await render_vertical(tmp_path / "source.mp4", output, 0, 8,
                          [TimedText(3, 5, "Ocean waves")], speaker_focus="center",
                          watermark_path=logo, cutaways=broll.selection("project"))
    cap = cv2.VideoCapture(str(output))
    assert cap.get(7) / cap.get(5) == pytest.approx(8, abs=0.1)
    for second in (1, 4, 7):
        cap.set(cv2.CAP_PROP_POS_MSEC, second*1000)
        ok, frame = cap.read()
        assert ok
        assert frame[950, 500, 0 if second == 4 else 2] > 200
        assert frame[:500, :, 1].max() > 200
        if second == 4:
            assert frame[1100:1450, :, 1].max() > 200
    cap.release()
    pcm = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", "3.5", "-i", str(output),
                                   "-t", "1", "-ac", "1", "-ar", "8000", "-f", "f32le", "-"])
    spectrum = abs(np.fft.rfft(np.frombuffer(pcm, dtype="<f4")))
    assert spectrum[440] > 10 * spectrum[880]
