"""Local rights-confirmed footage, with immutable per-project selections."""

import asyncio
import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from uuid import uuid4

import aiofiles
import cv2
from fastapi import APIRouter, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from app.config import settings
from app.taste import _tokens

router = APIRouter(prefix="/api/broll")
MAX_BYTES = 250 * 1024**2


def library():
    return settings.storage_path / "broll"


def asset_path(asset_id: str):
    if not re.fullmatch("[0-9a-f]{64}", asset_id):
        raise HTTPException(422, "Invalid footage selection.")
    return library() / f"{asset_id}.mp4"


def _inspect(path):
    capture = cv2.VideoCapture(str(path))
    try:
        fps = capture.get(cv2.CAP_PROP_FPS)
        duration = capture.get(cv2.CAP_PROP_FRAME_COUNT) / fps if fps > 0 else 0
        if not 1.2 <= duration <= 8.2 or not capture.read()[0]:
            raise ValueError
        return duration
    finally:
        capture.release()


def _normalize(source, output, container="mov"):
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-protocol_whitelist", "file",
        "-f", container, "-i", str(source), "-map", "0:V:0", "-an", "-sn", "-dn",
        "-t", "8", "-map_metadata", "-1", "-map_chapters", "-1",
        "-vf", "scale=1920:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "setsar=1,fps=30", "-c:v", "libx264", "-threads", "2", "-preset", "veryfast",
        "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output),
    ], check=True, timeout=120, capture_output=True)
    return _inspect(output)


@router.post("", status_code=201)
async def upload(file: UploadFile, tags: str = Form(max_length=180),
                 license_note: str = Form(max_length=240), confirmed: bool = Form(False)):
    tags = " ".join(tags.split())
    license_note = license_note.strip()
    if not confirmed or not license_note or not _tokens(tags):
        raise HTTPException(422, "Add descriptive tags and confirm the rights to this footage.")
    root = library()
    root.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(json.dumps([tags, license_note]).encode())
    with tempfile.TemporaryDirectory(dir=root) as work:
        source, output = Path(work) / "input.mov", Path(work) / "clip.mp4"
        size = 0
        async with aiofiles.open(source, "wb") as target:
            while chunk := await file.read(1024**2):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(413, "Use a video under 250 MB.")
                digest.update(chunk)
                await target.write(chunk)
        key = digest.hexdigest()
        metadata = root / f"{key}.json"
        if metadata.exists() and asset_path(key).exists():
            return json.loads(metadata.read_text(encoding="utf8"))
        try:
            duration = await asyncio.to_thread(_normalize, source, output)
        except (ValueError, subprocess.SubprocessError, cv2.error):
            raise HTTPException(422, "Choose MP4 or MOV footage at least 1.2s long.") from None
        record = dict(id=key, tags=tags, license_note=license_note, duration=duration)
        temporary = Path(work) / "metadata.json"
        temporary.write_text(json.dumps(record), encoding="utf8")
        output.replace(asset_path(key))
        temporary.replace(metadata)
        return record


@router.get("")
def inventory():
    return [json.loads(p.read_text(encoding="utf8"))
            for p in sorted(library().glob("*.json"), key=lambda f: -f.stat().st_mtime)
            if re.fullmatch("[0-9a-f]{64}", p.stem) and asset_path(p.stem).is_file()]


@router.get("/{asset_id}")
def preview(asset_id: str):
    path = asset_path(asset_id)
    if not path.is_file():
        raise HTTPException(404, "Footage unavailable.")
    return FileResponse(path, media_type="video/mp4")


def resolve_selection(ids):
    unique = list(dict.fromkeys(ids))
    if len(unique) > 40:
        raise HTTPException(422, "Choose at most 40 cutaways.")
    result = []
    for key in unique:
        path = asset_path(key)
        if not path.is_file() or not path.with_suffix(".json").is_file():
            raise HTTPException(422, "Selected footage is unavailable. Refresh your library.")
        result.append(json.loads(path.with_suffix(".json").read_text(encoding="utf8")))
    return result


def save_selection(project_id, items):
    if not items:
        return
    root = settings.storage_path / project_id
    root.mkdir(parents=True, exist_ok=True)
    temp = root / f"{uuid4().hex}.tmp"
    temp.write_text(json.dumps(items), encoding="utf8")
    temp.replace(root / "cutaways.json")


def selection(project_id):
    path = settings.storage_path / project_id / "cutaways.json"
    return json.loads(path.read_text(encoding="utf8")) if path.is_file() else []


def plan(items, cues, start, keep_ranges):
    """Rank matches on retained speech, leaving the opener and payoff visible."""
    if not items:
        return []
    total = sum(b-a for a, b in keep_ranges)
    candidates = []
    tags = [(i, set(_tokens(item["tags"]))) for i, item in enumerate(items)]
    for cue in cues:
        cursor = 0.0
        for left, right in keep_ranges:
            lo = max(left, cue.start_seconds - start)
            hi = min(right, cue.end_seconds - start)
            if hi > lo:
                words = [w for w in getattr(cue, "words", ())
                         if lo <= w.start_seconds - start < hi]
                if words or not getattr(cue, "words", ()):
                    text = " ".join(w.text for w in words) if words else cue.text
                    terms = set(_tokens(text))
                    for i, keys in tags:
                        common = keys & terms
                        if not common:
                            continue
                        offset = next((w.start_seconds - start for w in words
                                       if common.intersection(_tokens(w.text))), lo)
                        at = max(2.0, cursor + offset - left)
                        if at >= cursor + hi - left:
                            continue
                        length = min(2.6, items[i]["duration"] - 0.06, total - at - 2)
                        if length >= 1.1:
                            score = len(common) + len(common) / len(keys)
                            if items[i].get("source_url"):
                                score *= 0.25
                            candidates.append((-score, at, i, length))
            cursor += right - left
    picks = []
    used = set()
    for _, at, i, length in sorted(candidates):
        if i in used or any(abs(at - t) < 8 for t, _, _ in picks):
            continue
        used.add(i)
        picks.append((at, length, asset_path(items[i]["id"])))
        if len(picks) >= min(3, max(1, int(total // 12))):
            break
    return sorted(picks)


def compose(command, graph, shots, profile):
    for index, (at, length, path) in enumerate(shots, 1):
        source = "base" if index == 1 else f"cutaway{index-1}"
        command.extend(["-t", str(length), "-i", str(path)])
        graph += (
            f";[{index}:v]scale={profile.width}:{profile.height}:"
            f"force_original_aspect_ratio=increase,crop={profile.width}:{profile.height},"
            f"setsar=1,setpts=PTS-STARTPTS+{at:.6f}/TB[insert{index}];"
            f"[{source}][insert{index}]overlay=eof_action=pass:repeatlast=0:"
            f"enable='between(t,{at:.6f},{at+length:.6f})'[cutaway{index}]"
        )
    return graph, f"cutaway{len(shots)}" if shots else "base"
