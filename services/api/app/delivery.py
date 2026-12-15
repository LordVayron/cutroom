"""On-demand local exports. No approval or learning side effects."""
import json
import re
import subprocess
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from fastapi import HTTPException
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.taste import _tokens


def stem(title):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]', " ", title)
    name = " ".join(name.split()).encode()[:180].decode(errors="ignore").strip(" .") or "Clip"
    if re.fullmatch(r"CON|PRN|AUX|NUL|COM\d|LPT\d", name.split(".")[0].rstrip(), re.I):
        name = "_" + name
    return name


def caption(clip, transcript):
    spans = json.loads(clip.timeline or "[]") or [
        {"start": clip.start_seconds, "end": clip.end_seconds, "skip": False}
    ]
    edits = json.loads(clip.caption_overrides or "{}")
    lines = [edits.get(s.id, s.text) for s in sorted(transcript, key=lambda s: s.start_seconds)
             if any(not t["skip"] and s.start_seconds < t["end"] and s.end_seconds > t["start"]
                    for t in spans)]
    text = " ".join(" ".join(lines).split())
    words = Counter(_tokens(text))
    words.update(_tokens(clip.title) * 2)
    stop = set("para pero esta este esto como cuando porque sobre tiene donde todo desde entre "
               "that just really very actually going part parte clip podcast "
               "like know think something people could would should doing going every".split())
    episode = Counter(_tokens(" ".join(s.text for s in transcript)))
    # Downweight vocabulary speakers use throughout the episode.
    ordered = sorted(words, key=lambda w: words[w] / (1 + episode[w]) ** 0.5, reverse=True)
    topics = [w for w in ordered
              if w.isalpha() and w not in stop and 4 <= len(w) <= 28][:4]
    sentences = re.split(r"(?<=[.!?])\s+", text)
    quote = max((s for s in sentences if 24 <= len(s) <= 220 and s.endswith((".", "!", "?"))
                 and s.casefold() != clip.title.casefold()),
                key=lambda s: len(set(_tokens(s)) & set(topics)), default="")
    tags = " ".join("#" + w.capitalize() for w in topics)
    return "\n\n".join(filter(None, [clip.title, quote, tags]))


def merged_title(first):
    return re.sub(r"(?i)\s*[–—-]?\s*part(?:e)?\s+\d+$", "", first.title) or first.title


def combined_caption(clips, transcript):
    first, second = sorted(clips, key=lambda c: c.start_seconds)
    sections = [merged_title(first)]
    tags = []
    for clip in (first, second):
        for part in caption(clip, transcript).split("\n\n")[1:]:
            if part.startswith("#"):
                tags.extend(part.split())
            elif part not in sections:
                sections.append(part)
    return "\n\n".join(sections + [" ".join(list(dict.fromkeys(tags))[:6])]).strip()


def package(clips, transcript, merge):
    temp = TemporaryDirectory()
    try:
        if merge:
            first, second = sorted(clips, key=lambda c: c.start_seconds)
            path = Path(temp.name) / "joined.mp4"
            name = merged_title(first)
            # Normalize each decoded stream to its own zero before joining.
            subprocess.run([
                "ffmpeg", "-nostdin", "-loglevel", "error", "-i", first.render_path,
                "-i", second.render_path, "-filter_complex",
                "[0:v]setpts=PTS-STARTPTS[v0];[0:a]asetpts=PTS-STARTPTS[a0];"
                "[1:v]setpts=PTS-STARTPTS[v1];[1:a]asetpts=PTS-STARTPTS[a1];"
                "[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]",
                "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-threads", "3",
                "-preset", "veryfast", "-crf", "17", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", str(path)
            ], check=True, timeout=600, capture_output=True)
            filename = stem(name) + ".mp4"
        else:
            path = Path(temp.name) / "clips.zip"
            filename = "Clips.zip"
            used = set()
            with ZipFile(path, "w") as archive:
                for clip in clips:
                    base = name = stem(clip.title)
                    i = 1
                    while name.casefold() in used:
                        i += 1
                        name = f"{base} ({i})"
                    used.add(name.casefold())
                    archive.write(clip.render_path, name + ".mp4")
                    archive.writestr(name + ".txt", caption(clip, transcript))
        return FileResponse(path, filename=filename, background=BackgroundTask(temp.cleanup))
    except (OSError, subprocess.SubprocessError) as exc:
        temp.cleanup()
        raise HTTPException(503, "Export failed. Check free space and renders.") from exc
