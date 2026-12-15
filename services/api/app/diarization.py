"""Local speaker turns. Voice vectors live only for a single analysis."""

import logging
import os
import subprocess
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.config import settings

RATE = 16000
_LOCK = threading.Lock()
logger = logging.getLogger(__name__)


def _path():
    return Path(os.getenv("CUTROOM_SPEAKER_MODEL") or
                settings.storage_path / "voice-models" / "speaker.onnx")


def model_stamp():
    paths = [_path(), _path().with_name("vad.onnx")]
    if not all(path.is_file() for path in paths):
        return ""
    return ":".join(str(p.stat().st_mtime_ns) for p in paths)


@lru_cache(maxsize=1)
def _models(stamp):
    import sherpa_onnx as sherpa

    path = _path()
    config = sherpa.VadModelConfig()
    config.silero_vad.model = str(path.with_name("vad.onnx"))
    config.silero_vad.min_silence_duration = 0.28
    config.silero_vad.min_speech_duration = 0.35
    config.silero_vad.max_speech_duration = 30
    speaker = sherpa.SpeakerEmbeddingExtractorConfig(model=str(path), num_threads=2)
    return sherpa.SpeakerEmbeddingExtractor(speaker), config


def _windows(pcm, vad_config):
    import sherpa_onnx as sherpa

    vad = sherpa.VoiceActivityDetector(vad_config, buffer_size_in_seconds=130)
    for offset in range(0, len(pcm), 512):
        vad.accept_waveform(pcm[offset:offset+512])
    vad.flush()
    while not vad.empty():
        segment = vad.front
        first = max(0, segment.start)
        last = min(len(pcm), first + len(segment.samples))
        vad.pop()
        if last - first < RATE * 0.78:
            continue
        # Use intact utterances for short answers, overlapping windows
        # for a continuous discussion without gaps between speakers.
        count = 1 if last-first <= RATE*3 else 1 + round((last-first-RATE*2)/(RATE*0.8))
        width = min(last-first, 2*RATE) if count > 1 else last-first
        offsets = np.linspace(first, last-width, count, dtype=int)
        boundaries = [first] + [int((a+b+width)/2) for a, b in zip(offsets, offsets[1:])]
        boundaries.append(last)
        for i, left in enumerate(offsets):
            yield boundaries[i]/RATE, boundaries[i+1]/RATE, pcm[left:left+width]


def cluster(vectors):
    """Average-link clustering avoids chaining weak matches between guests."""
    matrix = np.asarray(vectors)
    affinity = matrix @ matrix.T
    np.fill_diagonal(affinity, -np.inf)
    groups = [[i] for i in range(len(matrix))]
    while len(groups) > 1:
        i, j = np.unravel_index(np.argmax(affinity), affinity.shape)
        if affinity[i, j] < 0.39:
            break
        a, b = len(groups[i]), len(groups[j])
        mean = (affinity[i]*a + affinity[j]*b) / (a+b)
        affinity[i, :] = affinity[:, i] = mean
        affinity[i, i] = -np.inf
        affinity[j, :] = affinity[:, j] = -np.inf
        groups[i].extend(groups[j])
        groups[j] = []
    labels = [0]*len(matrix)
    ordered = sorted((g for g in groups if g), key=min)
    for label, group in enumerate(ordered, 1):
        for index in group:
            labels[index] = label
    return labels


def _analyze(pcm, stamp):
    extractor, vad_config = _models(stamp)
    vectors, times = [], []
    for left, right, sample in _windows(pcm, vad_config):
        stream = extractor.create_stream()
        stream.accept_waveform(RATE, sample)
        stream.input_finished()
        if not extractor.is_ready(stream):
            continue
        vector = np.asarray(extractor.compute(stream))
        norm = np.linalg.norm(vector)
        if np.isfinite(norm) and norm > 0:
            vectors.append(vector / norm)
            times.append((left, right))
    if not vectors:
        return []
    labels = cluster(vectors)
    # A window straddling a change can form a singleton blended voice.
    # Reject ambiguous boundaries instead of claiming a new participant.
    for i, (left, right) in enumerate(times):
        if right-left < 1.4 and labels.count(labels[i]) == 1 and len(times) > 2:
            labels[i] = 0
    turns = []
    for (left, right), label in zip(times, labels, strict=True):
        if not label:
            continue
        if turns and turns[-1]["speaker"] == label and left-turns[-1]["end"] < 0.36:
            turns[-1]["end"] = round(right, 3)
        else:
            turns.append(dict(start=round(left, 3), end=round(right, 3), speaker=label))
    ids = {}
    for turn in turns:
        turn["speaker"] = ids.setdefault(turn["speaker"], len(ids)+1)
    return turns


def speaker_turns(path, start, end):
    stamp = model_stamp()
    if not stamp:
        return None
    try:
        decoded = subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-t", str(end-start),
            "-i", str(path), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-",
        ], timeout=45, check=True, capture_output=True)
        with _LOCK:
            return _analyze(np.frombuffer(decoded.stdout, dtype="<f4"), stamp)
    except (ImportError, OSError, subprocess.SubprocessError, ValueError, RuntimeError):
        logger.warning("Voice analysis unavailable. Using visual tracking.")
        return None


def guided_votes(votes, turns, start, interval, signatures, memory):
    """Associate a voice with a pane only after sustained visible articulation."""
    if not turns or not votes or len(votes[0]) < 2:
        return votes
    labels = [next((t["speaker"] for t in turns
                    if t["start"] <= start+i*interval < t["end"]), None)
              for i in range(len(votes))]
    scores = np.asarray(votes, dtype=float)
    result = scores.copy()
    for label in set(labels) - {None}:
        indices = [i for i, value in enumerate(labels) if value == label]
        evidence = scores[indices]
        winner = np.argmax(evidence, axis=1)
        ordered = np.sort(evidence, axis=1)
        clear = (ordered[:, -1] >= 2.4) & (ordered[:, -1] > ordered[:, -2]*1.35 + 0.4)
        counts = np.bincount(winner[clear], minlength=scores.shape[1])
        best = int(np.argmax(counts))
        confident = counts[best] >= 2 and counts[best] >= 0.68*counts.sum()
        if confident and signatures[best] is not None:
            memory[label] = signatures[best]
        elif not confident and label in memory:
            matches = [float(memory[label] @ v) if v is not None else 0 for v in signatures]
            if max(matches) < 0.85 or max(matches)-sorted(matches)[-2] < 0.16:
                continue
            best = int(np.argmax(matches))
        elif not confident:
            continue
        for i in indices:
            if scores[i, best] >= 0.8:
                result[i, best] = max(3.1, 1.45 * scores[i, best])
                for j in range(scores.shape[1]):
                    if j != best:
                        result[i, j] *= 0.65
    return result.tolist()


def remember_seat(seats, label, observations, default):
    """Keep shot-local positions separate from clip-wide voice labels."""
    first, second = sorted(observations, key=lambda o: -o.mouth_motion)[:2]
    clear = first.mouth_motion >= max(2.4, second.mouth_motion*1.35 + 0.4)
    if clear:
        history = seats.setdefault(label, [])
        history.append(first.center)
        del history[:-5]
    history = seats.get(label, [])
    if len(history) < 2:
        return default
    typical = float(np.median(history))
    if sum(abs(x-typical) < 0.12 for x in history) < max(2, len(history)*0.65):
        return default
    nearby = [o for o in observations if abs(o.center-typical) < 0.12]
    return nearby[0].center if len(nearby) == 1 else default
