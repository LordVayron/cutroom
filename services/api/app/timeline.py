"""Source-clock edit decisions and compact audio previews."""

import subprocess

import numpy as np
from fastapi import HTTPException


def validate(spans, start, end):
    if not spans:
        return []
    result = []
    cursor = round(start, 3)
    kept = 0
    for row in spans:
        item = row.model_dump()
        item["start"], item["end"] = round(row.start, 3), round(row.end, 3)
        if item["start"] != cursor or item["end"] - cursor < 0.14999:
            raise HTTPException(422, "Keep sections adjacent and at least 150 ms long.")
        if not row.skip:
            kept += item["end"] - cursor
        cursor = item["end"]
        result.append(item)
    if cursor != round(end, 3) or kept < 2.99999:
        raise HTTPException(422, "Cover the full trim and keep at least three seconds.")
    return result


def peaks(path, start, duration):
    audio = subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-t", str(duration),
        "-i", str(path), "-vn", "-ac", "1", "-ar", "8000", "-f", "f32le", "-",
    ], capture_output=True, timeout=35, check=True)
    pcm = np.frombuffer(audio.stdout, dtype="<f4")
    if not len(pcm):
        return []
    blocks = np.array_split(np.abs(pcm), min(1200, len(pcm)))
    values = np.array([block.max() for block in blocks])
    return np.rint(100 * np.sqrt(np.clip(values / max(0.001, float(values.max())), 0, 1))).tolist()
