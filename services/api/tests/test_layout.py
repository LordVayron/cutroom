import cv2
import numpy as np
import pytest

from app.layout import _scene_changed, _summarize_scene, camera_tiles, classify_layout
from app.media import _podcast_duo_regions


def _grid():
    frame = np.zeros((360, 640, 3), dtype=np.uint8)
    cv2.rectangle(frame, (10, 10), (310, 180), (160, 160, 160), -1)
    cv2.rectangle(frame, (330, 10), (630, 180), (210, 210, 210), -1)
    faces = [(100, 40, 55, 55), (430, 40, 55, 55)]
    return frame, faces


def test_verified_camera_tiles_contain_distinct_simultaneous_people():
    frame, faces = _grid()
    result = classify_layout(frame, faces)
    assert result["composition"] == "duo"
    assert result["people"] == 2
    assert len(result["tiles"]) == 2


def test_one_speaker_never_creates_a_background_pane():
    frame, faces = _grid()
    assert camera_tiles(frame, faces[:1]) == []
    assert classify_layout(frame, faces[:1])["composition"] != "duo"


def test_two_people_in_a_shared_shot_preserve_composition():
    frame = np.full((360, 640, 3), 100, dtype=np.uint8)
    result = classify_layout(frame, [(100, 50, 75, 75), (450, 50, 75, 75)])
    assert result["kind"] == "shared_camera"
    assert result["composition"] == "source"


def test_faces_from_alternating_shots_never_become_a_grid():
    samples = [dict(kind="single_speaker", confidence=0.8, tiles=[], people=1,
                    composition="single") for _ in range(4)]
    assert _summarize_scene(samples, 0, 4)["composition"] == "single"


def test_uncertain_or_disappearing_tiles_fall_back_to_full_frame():
    frame, faces = _grid()
    grid = classify_layout(frame, faces)
    uncertain = dict(kind="scene_or_graphics", composition="source", people=0,
                     confidence=0.4, tiles=[])
    assert _summarize_scene([grid, uncertain, uncertain], 0, 3)["composition"] == "group"


def test_moving_between_closeups_registers_a_camera_cut():
    dark = np.zeros((180, 320, 3), dtype=np.uint8)
    light = np.full((180, 320, 3), 180, dtype=np.uint8)
    assert _scene_changed(dark, light)
    assert not _scene_changed(dark, dark)


def test_duo_cannot_run_without_a_verified_layout(tmp_path):
    assert _podcast_duo_regions(tmp_path / "unused.mp4", 0, 10) is None


@pytest.mark.asyncio
async def test_failed_duo_verification_falls_back_to_filled_crop(tmp_path, monkeypatch):
    from app import media

    monkeypatch.setattr(media, "_podcast_duo_regions", lambda *_: None)
    report = {"scenes": [
        {"start": 0, "end": 3, "composition": "duo", "tiles": [[0, 0, 300, 170]]},
    ]}
    filters = await media._layout_framing(
        tmp_path / "unused.mp4", 0, 3, media.PLATFORM_PROFILES["tiktok"], report, "auto", "0"
    )
    assert "pad=" not in filters
    assert "force_original_aspect_ratio=decrease" not in filters
    assert "[camera" not in filters
    assert "crop=1080:1920" in filters


def test_borderless_grid_requires_two_seams_and_four_separate_people():
    frame = np.zeros((360, 640, 3), dtype=np.uint8)
    heads = [(x, y, 60, 60) for y in (50, 225) for x in (105, 450)]
    assert not camera_tiles(frame, heads)
    frame[:, 320:] = 90
    assert not camera_tiles(frame, heads)
    frame[180:] += 110
    assert camera_tiles(frame, heads) == [
        [0, 0, 320, 180], [320, 0, 320, 180],
        [0, 180, 320, 180], [320, 180, 320, 180],
    ]


def shared(*heads):
    return dict(kind="shared_camera", heads=heads, tiles=[], people=len(heads),
                composition="source", confidence=0.75)


def test_panels_require_stable_simultaneous_faces():
    a, b, c = (40, 80, 60, 60), (480, 70, 60, 60), (240, 80, 50, 50)
    steady = [shared(a, b), shared(b, a)] * 3
    assert _summarize_scene(steady, 0, 3)["composition"] == "pair"
    assert _summarize_scene([shared(a, c, b)] * 6, 0, 3)["composition"] == "group"
    assert _summarize_scene([*steady, shared(c, b)], 0, 4)["composition"] == "group"
    assert _summarize_scene([shared(a), shared(b)] * 3, 0, 3)["composition"] == "source"


@pytest.mark.asyncio
@pytest.mark.parametrize("platform", ["tiktok", "linkedin"])
async def test_pair_group_and_solo_switch_on_the_original_clock(tmp_path, platform):
    import subprocess

    from app import media

    pair = shared((60, 70, 60, 60), (510, 70, 60, 60))
    scenes = [_summarize_scene([pair] * 4, 0, 1),
              _summarize_scene([pair], 1, 2),
              {"start": 2, "end": 3, "composition": "single"}]
    report = dict(width=640, height=360, scenes=scenes)
    graph = await media._layout_framing(
        tmp_path / "unused.mp4", 0, 3, media.PLATFORM_PROFILES[platform], report,
        "auto", "(iw-ow)/2",
    )
    frames = subprocess.check_output([
        "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
        "color=black:s=640x360:r=5:d=3,drawbox=x=60:y=70:w=60:h=60:c=red:t=fill,"
        "drawbox=x=510:y=70:w=60:h=60:c=blue:t=fill",
        "-filter_complex", graph + "[framed]scale=108:192[out]",
        "-map", "[out]", "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ])
    pixels = np.frombuffer(frames, dtype=np.uint8).reshape((-1, 192, 108, 3))
    assert len(pixels) == 15
    assert pixels[0, :96, :, 0].max() > 200
    assert pixels[4, 96:, :, 2].max() > 200
    assert pixels[5, :, :54, 0].max() > 200
    assert pixels[9, :, 54:, 2].max() > 200
    assert pixels[10:].max() < 20
    single = await media._layout_framing(
        tmp_path / "unused.mp4", 0, 3, media.PLATFORM_PROFILES[platform], report,
        "single", "(iw-ow)/2",
    )
    assert "vstack" not in single and "gblur" not in single


@pytest.mark.asyncio
async def test_late_scene_does_not_leak_preroll_or_drop_first_frame(tmp_path):
    import subprocess

    import numpy as np

    from app import media

    report = {"scenes": [
        {"start": 0, "end": 8.1, "composition": "single"},
        {"start": 8.1, "end": 9.3, "composition": "group"},
        {"start": 9.3, "end": 10, "composition": "single"},
    ]}
    profile = media.PlatformProfile(108, 192, 0, 0, {})
    graph = await media._layout_framing(
        tmp_path / "unused.mp4", 0, 10, profile, report, "auto", "(iw-ow)/2"
    )
    assert "not(mod(n,12))" in graph
    data = subprocess.check_output([
        "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
        "color=black:s=320x180:r=10:d=10,drawbox=x=0:y=0:w=100:h=180:c=red:t=fill",
        "-filter_complex", graph + "[framed]format=rgb24[out]", "-map", "[out]",
        "-fps_mode", "passthrough", "-f", "rawvideo", "-",
    ])
    frames = np.frombuffer(data, dtype=np.uint8).reshape(100, 192, 108, 3)
    red = frames[:, 96, 12, 0]
    assert max(red[:81]) < 20 and min(red[81:93]) > 200 and max(red[93:]) < 20
