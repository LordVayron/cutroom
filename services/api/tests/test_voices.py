import subprocess

import numpy as np

from app.voices import audible, preserve_order, speech_levels


def test_silent_reactions_do_not_vote_for_a_speaker(tmp_path):
    audio = tmp_path / "voice.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=1", "-af", "adelay=1000",
                    str(audio)], check=True)
    levels = speech_levels(audio, 0, 2)
    assert not audible(levels, 0.5)
    assert audible(levels, 1.5)
    assert audible(None, 0.5)


def test_pane_order_changes_only_on_unambiguous_matching_contexts():
    left, right, other = np.eye(3)
    assert preserve_order([left, right], [right, left])
    assert not preserve_order([left, right], [right, other])
    assert not preserve_order([left, left], [left, left])


def test_synchrony_breaks_ties_but_silence_never_selects_a_reaction():
    from app.voices import synchronized_votes

    levels = np.repeat([0, 1, 0, 1, 0, 1, 0, 1], 20)
    movement = [[7, 0], [4, 4]] * 4
    votes = synchronized_votes(movement, levels, 0.4)
    assert votes[0] == [0, 0]
    assert votes[3][1] > votes[3][0]
    assert synchronized_votes(movement, None, 0.4) == movement
