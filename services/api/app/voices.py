"""Local speech timing and temporary, clip-scoped camera continuity."""

import subprocess
from pathlib import Path

import cv2
import numpy as np


def speech_levels(source: Path, start: float, end: float) -> np.ndarray | None:
    """Measure speech-band energy every 20 ms on the same clock as video."""
    try:
        audio = subprocess.run([
            "ffmpeg", "-v", "error", "-ss", str(start), "-t", str(end-start),
            "-i", str(source), "-vn", "-af", "highpass=f=100,lowpass=f=3600",
            "-ac", "1", "-ar", "8000", "-f", "f32le", "pipe:1",
        ], capture_output=True, timeout=30, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    pcm = np.frombuffer(audio.stdout, dtype="<f4")
    if len(pcm) < 160:
        return None
    blocks = pcm[:len(pcm)//160*160].reshape(-1, 160)
    db = 10 * np.log10(np.mean(blocks**2, axis=1) + 1e-12)
    floor = max(-56, min(-38, float(np.percentile(db, 90)) - 22))
    return np.clip((db - floor) / 10, 0, 1)


def audible(levels, offset):
    if levels is None:
        return True
    center = round(offset * 50)
    span = levels[max(0, center-5):center+9]
    return len(span) == 0 or float(span.mean()) > 0.2


def synchronized_votes(activity, levels, interval):
    """Prefer mouth movement that rises and falls with nearby speech."""
    if levels is None or not activity:
        return activity
    energy = []
    for i in range(len(activity)):
        center = round(i * interval * 50)
        span = levels[max(0, center - 5):center + 9]
        energy.append(float(span.mean()) if len(span) else 1.0)
    output = []
    motion = np.asarray(activity, dtype=float)
    for i, row in enumerate(motion):
        window = slice(max(0, i - 5), i + 6)
        voice = np.asarray(energy[window])
        scores = row.copy() if energy[i] > 0.2 else np.zeros_like(row)
        if len(voice) >= 6 and voice.std() >= 0.18:
            for j, trace in enumerate(motion[window].T):
                if scores[j] and trace.std() > 0.5:
                    # Bound influence because laughter, music and off-camera
                    # speech can also correlate with a listener's movement.
                    scores[j] *= 1 + 0.35 * np.corrcoef(voice, trace)[0, 1]
        output.append(scores.tolist())
    return output


def context_signature(frame, box):
    x, y, w, h = box
    # The lower part of each panel captures clothing and set colors. Never
    # persist these descriptors or match them between recordings.
    patch = frame[y + h*2//3:y+h, x:x+w]
    if not patch.size:
        return None
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1, 2], None, [12, 4, 4], [0, 180, 0, 256, 0, 256])
    return cv2.normalize(hist, hist).flatten()


def preserve_order(previous, current):
    if not previous or any(item is None for item in [*previous, *current]):
        return False
    similarity = np.array(previous) @ np.array(current).T
    straight = similarity[0, 0] + similarity[1, 1]
    swapped = similarity[0, 1] + similarity[1, 0]
    return min(similarity[0, 1], similarity[1, 0]) > 0.78 and swapped > straight + 0.32
