"""Scene-aware layout analysis. Uncertain geometry always preserves the source."""

import hashlib
import json
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from app.diarization import model_stamp, speaker_turns

LAYOUT_VERSION = 8


def _grid_seam(gray):
    """Find a sustained image discontinuity near a potential panel divider."""
    middle = gray.shape[1] // 2
    strip = gray[:, middle - 6:middle + 7].astype(np.int16)
    if strip.shape[1] < 13:
        return None
    support = (np.abs(np.diff(strip, axis=1)) >= 12).mean(axis=0)
    best = int(support.argmax())
    if support[best] >= max(0.45, np.median(support) * 2.5):
        return middle - 5 + best
    return None


def _edge_to_edge_tiles(gray, faces):
    height, width = gray.shape
    x = _grid_seam(gray)
    if not x or len(faces) not in (2, 4):
        return []
    y = _grid_seam(gray.T) if len(faces) == 4 else height
    if not y:
        return []
    rows = [(0, y), (y, height)] if y < height else [(0, height)]
    tiles = []
    for top, bottom in rows:
        for left, right in ((0, x), (x, width)):
            inside = [f for f in faces if left <= f[0] and top <= f[1]
                      and f[0] + f[2] <= right and f[1] + f[3] <= bottom]
            if len(inside) != 1:
                return []
            tiles.append([left, top, right - left, bottom - top])
    return tiles


def camera_tiles(frame, faces) -> list[list[int]]:
    """Require rectangular camera boundaries and distinct simultaneous faces."""
    height, width = frame.shape[:2]
    if len(faces) < 2:
        return []
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    if tiles := _edge_to_edge_tiles(gray, faces):
        return tiles
    edges = cv2.Canny(gray, 40, 100)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    boxes = []
    for contour in contours:
        perimeter = cv2.arcLength(contour, True)
        polygon = cv2.approxPolyDP(contour, perimeter * 0.025, True)
        if len(polygon) != 4 or not cv2.isContourConvex(polygon):
            continue
        boxes.append(cv2.boundingRect(polygon))
    # Camera tiles often have interrupted borders (microphones, low contrast).
    # Match long horizontal edges and verify both vertical sides as well.
    lines = cv2.HoughLinesP(edges, 1, np.pi / 180, 35,
                            minLineLength=width * 0.22, maxLineGap=8)
    horizontals = []
    if lines is not None:
        horizontals = [tuple(line[0]) for line in lines
                       if abs(int(line[0][1]) - int(line[0][3])) <= 2]
    for x1, y1, x2, _ in horizontals:
        expected_height = round((x2 - x1) * 9 / 16)
        if x2 - x1 >= width * 0.3:
            for top in (y1, y1 - expected_height):
                bottom = top + expected_height
                if top < 0 or bottom >= height:
                    continue
                if all(np.mean(np.any(edges[top:bottom, max(0, x - 3):min(width, x + 4)],
                                      axis=1)) >= 0.5 for x in (x1, x2)):
                    boxes.append((x1, top, x2 - x1, expected_height))
        for bx1, by1, bx2, _ in horizontals:
            if by1 - y1 < height * 0.24 or abs(x1 - bx1) > 8 or abs(x2 - bx2) > 8:
                continue
            left, right = min(x1, bx1), max(x2, bx2)
            supported = all(
                np.mean(np.any(edges[y1:by1, max(0, x - 3):min(width, x + 4)], axis=1))
                >= 0.65 for x in (left, right)
            )
            if supported:
                boxes.append((left, y1, right - left, by1 - y1))
    candidates = []
    for x, y, w, h in boxes:
        if w < width * 0.24 or h < height * 0.24 or not 1.15 < w / h < 2.5:
            continue
        if w * h > width * height * 0.65:
            continue
        enclosed = [index for index, (fx, fy, fw, fh) in enumerate(faces)
                    if x <= fx and y <= fy and fx + fw <= x + w and fy + fh <= y + h]
        if len(enclosed) == 1:
            candidates.append((w * h, [x, y, w, h], enclosed[0]))
    tiles: list[list[int]] = []
    used_faces: set[int] = set()
    for _, tile, face_index in sorted(candidates, reverse=True):
        if face_index in used_faces:
            continue
        x, y, w, h = tile
        overlaps = any(
            max(0, min(x + w, tx + tw) - max(x, tx))
            * max(0, min(y + h, ty + th) - max(y, ty)) > min(w * h, tw * th) * 0.1
            for tx, ty, tw, th in tiles
        )
        if not overlaps:
            tiles.append(tile)
            used_faces.add(face_index)
    return [[int(value) for value in tile] for tile in
            sorted(tiles, key=lambda tile: (tile[1], tile[0]))] if len(tiles) >= 2 else []


def classify_layout(frame, faces) -> dict:
    height, width = frame.shape[:2]
    tiles = camera_tiles(frame, faces)
    if tiles:
        return {"kind": "camera_grid", "confidence": 0.9, "tiles": tiles,
                "people": len(tiles), "composition": "duo"}
    if len(faces) >= 2:
        return {"kind": "shared_camera", "confidence": 0.75, "tiles": [],
                "people": len(faces), "composition": "source"}
    if len(faces) == 1:
        _, _, fw, fh = faces[0]
        if fw * fh / (width * height) >= 0.018:
            return {"kind": "single_speaker", "confidence": 0.8, "tiles": [],
                    "people": 1, "composition": "single"}
        return {"kind": "presentation", "confidence": 0.5, "tiles": [],
                "people": 1, "composition": "source"}
    return {"kind": "scene_or_graphics", "confidence": 0.4, "tiles": [],
            "people": 0, "composition": "source"}


def _scene_changed(before, after) -> bool:
    # Pixel difference catches camera edits; histogram distance distinguishes
    # those edits from normal hand/head movement within one composition.
    first = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY)
    second = cv2.cvtColor(after, cv2.COLOR_BGR2GRAY)
    difference = float(np.mean(cv2.absdiff(first, second)))
    histograms = [cv2.calcHist([image], [0], None, [32], [0, 256])
                  for image in (first, second)]
    for histogram in histograms:
        cv2.normalize(histogram, histogram)
    correlation = cv2.compareHist(*histograms, cv2.HISTCMP_CORREL)
    return difference > 38 or (difference > 19 and correlation < 0.7)


def _same_tiles(first, second) -> bool:
    if len(first) != len(second):
        return False
    return all(abs(a - b) <= 10 for left, right in zip(first, second, strict=True)
               for a, b in zip(left, right, strict=True))


def _podcast_faces(gray, frontal, profiles):
    """Merge front and side views of the same head before counting guests."""
    faces = list(frontal.detectMultiScale(gray, 1.1, 5, minSize=(22, 22)))
    for flipped in (False, True):
        image = cv2.flip(gray, 1) if flipped else gray
        for x, y, w, h in profiles.detectMultiScale(image, 1.1, 5, minSize=(24, 24)):
            if flipped:
                x = gray.shape[1] - x - w
            if y + h / 2 > gray.shape[0] * 0.76:
                continue
            if any(abs(x + w/2 - a - c/2) < max(w, c) * 0.72
                   and abs(y + h/2 - b - d/2) < max(h, d) * 0.72
                   for a, b, c, d in faces):
                continue
            faces.append((x, y, w, h))
    return [tuple(map(int, face)) for face in faces]


def _shared_plan(samples):
    shared = [s["heads"] for s in samples if len(s.get("heads", [])) >= 2]
    if len(shared) < max(2, len(samples) * 0.5):
        return None
    # A shared shot can be protected even when a moving guest cannot be isolated.
    group = dict(kind="shared_camera", composition="group", tiles=[],
                 people=max(map(len, shared)), confidence=round(len(shared) / len(samples), 2))
    if group["people"] > 2 or len(shared) < max(3, len(samples) * 0.8):
        return group
    tracks = np.array([sorted(pair, key=lambda f: f[0] + f[2] / 2) for pair in shared])
    envelopes = []
    for track in tracks.transpose(1, 0, 2):
        centers = track[:, :2] + track[:, 2:] / 2
        size = np.median(track[:, 2:], axis=0)
        if np.any(np.ptp(centers, axis=0) > size * 0.85):
            return group
        lo = track[:, :2].min(axis=0)
        hi = (track[:, :2] + track[:, 2:]).max(axis=0)
        envelopes.append([*lo.tolist(), *(hi - lo).tolist()])
    left, right = envelopes
    if right[0] - left[0] - left[2] < max(left[2], right[2]) * 0.65:
        return group
    return {**group, "composition": "pair", "heads": envelopes}


def _summarize_scene(samples: list[dict], start: float, end: float) -> dict:
    # Never carry a face/camera position from one shot into a different shot.
    grids = [sample for sample in samples if sample["kind"] == "camera_grid"]
    tile_evidence: list[list[list[int]]] = []
    for sample in grids:
        for tile in sample["tiles"]:
            match = next((group for group in tile_evidence
                          if _same_tiles([group[0]], [tile])), None)
            if match is None:
                tile_evidence.append([tile])
            else:
                match.append(tile)
    stable_tiles = [group[0] for group in tile_evidence if len(group) >= max(2, len(grids) * 0.25)]
    disjoint = all(
        max(0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
        * max(0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
        < min(a[2] * a[3], b[2] * b[3]) * 0.1
        for index, a in enumerate(stable_tiles) for b in stable_tiles[index + 1:]
    )
    stable_grid = bool(
        len(grids) >= 2 and len(grids) / len(samples) >= 0.75
        and len(stable_tiles) >= 2 and disjoint
    )
    if stable_grid:
        chosen = {**grids[0], "tiles": stable_tiles, "people": len(stable_tiles)}
    elif shared := _shared_plan(samples):
        chosen = shared
        if grids:
            chosen["composition"] = "group"
    elif len(grids) >= max(2, len(samples) * 0.5):
        chosen = {**grids[0], "tiles": [], "composition": "group"}
    elif all(sample["kind"] == "single_speaker" for sample in samples):
        chosen = samples[0]
    else:
        chosen = {"kind": "mixed_or_uncertain", "confidence": 0.4,
                  "composition": "source", "tiles": [],
                  "people": max(sample["people"] for sample in samples)}
        if all(sample["kind"] == samples[0]["kind"] for sample in samples):
            chosen = {**samples[0], "composition": "source", "tiles": []}
    # A cutaway can last only one sample. Do not require a stable pair
    # to protect both edges when there is already evidence of a group.
    if chosen["composition"] == "source" and chosen["people"] >= 2:
        chosen = {**chosen, "composition": "group"}
    return {**chosen, "start": round(start, 3), "end": round(end, 3)}


def read_sample(capture, timestamp, *, seek=False):
    """Decode forward between nearby samples instead of replaying each GOP."""
    target = timestamp * 1000
    if not seek:
        previous = capture.get(cv2.CAP_PROP_POS_MSEC)
        while previous < target and target - previous <= 1100:
            if not capture.grab():
                return False, None
            current = capture.get(cv2.CAP_PROP_POS_MSEC)
            if current <= previous:
                break
            if current >= target - 0.01:
                return capture.retrieve()
            previous = current
    capture.set(cv2.CAP_PROP_POS_MSEC, target)
    return capture.read()


def analyze_layout(source: Path, start: float, end: float) -> dict:
    """Cache a layout map before composition; timestamps are relative to this cut."""
    stat = source.stat()
    fingerprint = hashlib.sha256(
        f"{LAYOUT_VERSION}:{model_stamp()}:"
        f"{stat.st_size}:{stat.st_mtime_ns}:{start:.3f}:{end:.3f}".encode()
    ).hexdigest()[:24]
    cache = source.parent / "layout-cache" / f"{fingerprint}.json"
    if cache.exists():
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if cached.get("version") == LAYOUT_VERSION:
                return cached
        except (ValueError, OSError):
            pass
    capture = cv2.VideoCapture(str(source))
    if not capture.isOpened():
        capture.release()
        raise ValueError("Source video cannot be analyzed")
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    cascade = cv2.CascadeClassifier(
        cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    )
    profiles = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")
    duration = end - start
    if duration <= 0 or width <= 0 or height <= 0:
        capture.release()
        raise ValueError("Invalid source geometry or clip duration")
    scale = min(1, 640 / width)
    scenes: list[dict] = []
    samples: list[dict] = []
    previous = None
    scene_start = 0.0
    offset = 0.0
    try:
        while offset < duration:
            ok, frame = read_sample(capture, start + offset, seek=previous is None)
            if not ok:
                break
            small = cv2.resize(frame, (round(width * scale), round(height * scale)))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            faces = _podcast_faces(gray, cascade, profiles)
            classified = classify_layout(small, faces)
            if classified["kind"] == "shared_camera":
                classified["heads"] = faces
            changed = previous is not None and _scene_changed(previous, small)
            if changed and samples:
                # Refine the cut inside the sampling window instead of keeping
                # the previous composition for up to half a second after it.
                low, high = max(scene_start, offset - 0.5), offset
                for _ in range(4):
                    middle = (low + high) / 2
                    capture.set(cv2.CAP_PROP_POS_MSEC, (start + middle) * 1000)
                    middle_ok, middle_frame = capture.read()
                    if not middle_ok:
                        break
                    middle_small = cv2.resize(middle_frame, (small.shape[1], small.shape[0]))
                    if _scene_changed(previous, middle_small):
                        high = middle
                    else:
                        low = middle
                scenes.append(_summarize_scene(samples, scene_start, high))
                scene_start = high
                samples = []
            samples.append(classified)
            previous = small
            offset += 0.5
    finally:
        capture.release()
    if samples:
        scenes.append(_summarize_scene(samples, scene_start, duration))
    if not scenes:
        scenes = [{"start": 0.0, "end": duration, "kind": "unavailable",
                   "composition": "source", "confidence": 0, "tiles": [], "people": 0}]
    for scene in scenes:
        if width > height and scene["kind"] == "presentation":
            scene["composition"] = "group"
    if len(scenes) >= 3 and duration / len(scenes) < 5:
        for scene in scenes:
            if scene["composition"] in {"source", "single"}:
                scene.update(kind="edited_sequence", composition="source", confidence=0.6)
    for scene in scenes:
        if scene["composition"] == "pair":
            scene["heads"] = [[round(v / scale) for v in head] for head in scene["heads"]]
        else:
            scene.pop("heads", None)
        scene["tiles"] = [[round(value / scale) for value in tile]
                          for tile in scene["tiles"]]
    report = {"version": LAYOUT_VERSION, "width": width, "height": height,
              "scenes": scenes, "source_start": start, "source_end": end,
              "note": "Stable pairs can stack. Wider groups keep the shared view. "
                      "Camera grids require simultaneous visible people."}
    turns = speaker_turns(source, start, end)
    report["turns"] = turns or []
    report["voice_analysis"] = turns is not None
    if turns is None and model_stamp():
        return report
    cache.parent.mkdir(parents=True, exist_ok=True)
    temporary = cache.with_suffix(f".{uuid4().hex}.tmp")
    temporary.write_text(json.dumps(report), encoding="utf-8")
    temporary.replace(cache)
    return report
