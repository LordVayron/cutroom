from pathlib import Path

from app.domain import TimedText
from app.quality import (
    incomplete_cut_check,
    silence_check,
    subtitle_safety_check,
    subtitle_sync_check,
    summarize_quality,
)


def _caption_file(path: Path, left: int = 72, right: int = 240, vertical: int = 500) -> Path:
    path.write_text(
        "\n".join(
            (
                "[V4+ Styles]",
                (
                    "Style: Dynamic,Arial,64,&H00FFFFFF,&H00FFFFFF,&H00101010,"
                    "&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,"
                    f"{left},{right},{vertical},1"
                ),
                "[Events]",
                "Dialogue: 0,0:00:00.00,0:00:01.20,Dynamic,,0,0,0,,Hello",
            )
        ),
        encoding="utf-8",
    )
    return path


def test_subtitle_safety_uses_rendered_ass_margins(tmp_path: Path) -> None:
    transcript = [TimedText(10, 11, "Hello.")]
    safe, events = subtitle_safety_check(_caption_file(tmp_path / "safe.ass"), transcript)
    unsafe, _ = subtitle_safety_check(
        _caption_file(tmp_path / "unsafe.ass", right=40), transcript
    )

    assert safe["status"] == "pass"
    assert events == [(0.0, 1.2)]
    assert unsafe["status"] == "fail"


def test_linkedin_subtitle_safety_uses_its_own_profile(tmp_path: Path) -> None:
    transcript = [TimedText(10, 11, "Hello professionals.")]
    check, _ = subtitle_safety_check(
        _caption_file(tmp_path / "linkedin.ass", left=64, right=120, vertical=280),
        transcript,
        "linkedin",
    )

    assert check["status"] == "pass"


def test_silence_and_caption_desync_can_block_approval() -> None:
    intervals = [(0.0, 6.0)]
    events = [(0.2, 0.8), (1.0, 1.5), (2.0, 2.4), (3.0, 3.4)]

    assert silence_check(intervals, 10)["status"] == "fail"
    assert subtitle_sync_check(events, intervals)["status"] == "fail"


def test_incomplete_cut_detects_interrupted_transcript() -> None:
    transcript = [TimedText(9.0, 12.0, "A sentence already in progress")]

    result = incomplete_cut_check(transcript, 10.0, 12.0)

    assert result["status"] == "fail"
    assert "opening" in result["summary"]


def test_quality_summary_distinguishes_warning_from_failure() -> None:
    warning_checks = [
        {"status": "pass"},
        {"status": "warn"},
    ]
    failed_checks = warning_checks + [{"status": "fail"}]

    assert summarize_quality(warning_checks) == ("warning", 92)
    assert summarize_quality(failed_checks) == ("failed", 68)


def test_composition_checks_identify_risky_frames():
    import numpy as np

    from app.quality import _composition_checks, _frame_risks

    frame = np.zeros((640, 360), dtype=np.uint8)
    frame[420:430, 80:260] = 255
    assert _frame_risks(frame, []) == (True, False)
    frame[:, :180] = 128
    assert _frame_risks(frame, [(2, 100, 80, 80)]) == (False, True)
    assert _frame_risks(frame, [(110, 100, 80, 80)]) == (False, False)
    empty, crop, match = _composition_checks(6, [0, 1, 2], [3.1], 5, [1, 2, 3, 4])
    assert empty["status"] == "fail"
    assert crop["status"] == "warn" and "3.1s" in crop["summary"]
    assert match["status"] == "warn"
    assert all(c["status"] == "pass" for c in _composition_checks(8, [], [], 6, [1]))


def test_inspector_blocks_blank_video(tmp_path):
    import subprocess

    from app.quality import _visual_checks

    path = tmp_path / "blank.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=black:s=180x320:r=12:d=1", str(path)], check=True)
    checks = {item["key"]: item for item in _visual_checks(path)}
    assert checks["empty_frames"]["status"] == "fail"
