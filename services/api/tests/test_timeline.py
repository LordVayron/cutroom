import subprocess

import cv2
import numpy as np
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.domain import TimedText
from app.media import render_vertical
from app.schemas import TimelineSpan
from app.timeline import peaks, validate


def test_reject_ambiguous_edits():
    with pytest.raises(ValidationError):
        TimelineSpan(start=1, end=4, gain=80)
    for start, end in [(0.1, 6), (0, 2), (0, 7)]:
        with pytest.raises(HTTPException):
            validate([TimelineSpan(start=start, end=end)], 0, 6)
    with pytest.raises(HTTPException):
        validate([TimelineSpan(start=0, end=6, skip=True)], 0, 6)


@pytest.mark.asyncio
async def test_manual_cuts_preserve_clock_framing_captions_and_mute(tmp_path):
    source = tmp_path / "source.mp4"
    out = tmp_path / "out.mp4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
        "color=red:s=640x360:r=24:d=7,drawbox=x=320:w=320:h=360:c=blue:t=fill",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=7",
        "-c:v", "libx264", "-c:a", "aac", str(source),
    ], check=True)
    waveform = peaks(source, 1, 6)
    assert len(waveform) == 1200 and max(waveform) == 100
    sections = validate([
        TimelineSpan(start=1, end=3, frame="left", captions="upper"),
        TimelineSpan(start=3, end=5, skip=True),
        TimelineSpan(start=5, end=6, frame="right", mute=True, captions="off"),
        TimelineSpan(start=6, end=7, frame="right", gain=-12),
    ], 1, 7)
    transcript = [TimedText(1, 2, "Opening"), TimedText(3, 4, "Removed"),
                  TimedText(5, 6, "Secret"), TimedText(6, 7, "Ending")]
    await render_vertical(source, out, 1, 7, transcript, speaker_focus="center",
                          timeline=sections)
    cap = cv2.VideoCapture(str(out))
    assert cap.get(7) / cap.get(5) == pytest.approx(4, abs=0.05)
    for at, channel in [(500, 2), (2200, 0), (3500, 0)]:
        cap.set(cv2.CAP_PROP_POS_MSEC, at)
        ok, frame = cap.read()
        assert ok and frame[600, 540, channel] > 180
    cap.release()
    audio = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(out),
                                     "-vn", "-ac", "1", "-ar", "8000", "-f", "f32le", "-"])
    samples = abs(np.frombuffer(audio, dtype="<f4"))
    assert len(samples) / 8000 == pytest.approx(4, abs=0.05)
    assert samples[17500:22500].max() < 0.005
    assert samples[26000:30500].mean() < samples[2000:7000].mean() * 0.6
    text = out.with_suffix(".captions.ass").read_text().lower()
    assert "secret" not in text and "removed" not in text
    assert ",1000,," in text and "ending" in text and "0:00:03.00" in text
