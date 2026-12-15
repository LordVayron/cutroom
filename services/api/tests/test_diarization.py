import json
import subprocess
import wave

import numpy as np
import pytest

from app.diarization import cluster, guided_votes, model_stamp, remember_seat
from app.layout import analyze_layout
from app.media import FaceObservation


def test_voice_clustering_does_not_assume_a_speaker_count():
    a, b, c = np.eye(3)
    assert cluster([a, b, a, c, b]) == [1, 2, 1, 3, 2]


def test_voice_matching_survives_panel_reordering_and_ignores_quiet_motion():
    a, b, c = np.eye(3)
    turns = [dict(start=0, end=6, speaker=1)]
    memory = {}
    votes = [[5, 0, 1], [5, 0, 2], [6, 0, 1]]
    guided_votes(votes, turns, 0, 0.4, [a, b, c], memory)
    response = guided_votes([[3, 0, 2], [0, 0, 0]], turns, 3, 0.4, [b, c, a], memory)
    assert response[0][2] > response[0][0]
    assert response[1] == [0, 0, 0]
    assert guided_votes([[3, 0, 2]], turns, 4, 0.4, [b, c, c], memory) == [[3, 0, 2]]


def test_known_voice_can_resume_after_a_listener_reaction():
    seats = {}
    faces = [FaceObservation(0.2, 100, 5), FaceObservation(0.8, 200, 1)]
    for _ in range(2):
        remember_seat(seats, 1, faces, 0.2)
    quiet = [FaceObservation(0.2, 100, 1), FaceObservation(0.8, 200, 1)]
    assert remember_seat(seats, 1, quiet, 0.8) == 0.2
    assert remember_seat({}, 1, quiet, 0.8) == 0.8


@pytest.mark.skipif(not model_stamp(), reason="Optional local speaker models required")
def test_two_voices_return_across_camera_changes(tmp_path):
    audio = tmp_path / "conversation.wav"
    with wave.open(str(audio), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", ""))
        for voice, line in [
            ("slt", "The first step is to prepare a bowl of warm water before we begin."),
            ("kal", "Which kind of flowers do you recommend for a spring garden in the city?"),
            ("slt", "I prefer the yellow ones because they remind me of my childhood."),
            ("kal", "That was a really interesting answer and I will remember that."),
        ]:
            output.writeframes(subprocess.check_output([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"flite=text={line}:voice={voice}",
                "-ar", "16000", "-ac", "1", "-f", "s16le", "-",
            ]))
            output.writeframes(bytes(18000))
    source = tmp_path / "conversation.mkv"
    subprocess.run([
        "ffmpeg", "-v", "error", "-f", "lavfi", "-i",
        "color=white:s=320x180:r=12:d=18,negate=enable=between(t\\,4.7\\,9.2)"
        "+gte(t\\,13.5)", "-i", str(audio), "-c:a", "copy", "-c:v", "libx264", str(source),
    ], check=True)
    result = analyze_layout(source, 0, 17)
    assert len(result["scenes"]) >= 3
    assert [turn["speaker"] for turn in result["turns"]] == [1, 2, 1, 2]
    assert all(set(turn) == {"start", "end", "speaker"} for turn in result["turns"])
    assert "embedding" not in json.dumps(result)
    assert analyze_layout(source, 0, 17) == result
