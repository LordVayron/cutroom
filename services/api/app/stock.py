"""Optional Commons CC0 cutaways. Only fixed public topics leave the worker."""

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from uuid import uuid4

import cv2
import httpx

from app import broll
from app.config import settings
from app.taste import _tokens

TOPICS = {
    "ocean": "ocean sea waves océano mar olas",
    "beach": "beach playa",
    "forest": "forest woods trees bosque árboles",
    "mountain": "mountains mountain montaña montañas",
    "river": "river río",
    "waterfall": "waterfall cascada",
    "rain": "rain raining lluvia",
    "snow": "snow snowfall nieve",
    "sunset": "sunset atardecer",
    "clouds": "clouds nubes",
    "garden": "garden gardening jardín jardines",
    "flowers": "flower flowers flores",
    "coffee": "coffee café",
    "factory": "factory manufacturing fábrica",
    "airplane": "airplane planes aircraft avión aviones",
    "airport": "airport aeropuerto",
    "train": "railway train tren ferrocarril",
    "traffic": "traffic highway tráfico carretera",
    "city skyline": "skyline skyscraper skyscrapers rascacielos",
    "satellite": "satellite satellites satélite",
    "rocket": "rocket rockets cohete cohetes",
    "telescope": "telescope telescopio",
    "moon": "moon lunar luna",
    "galaxy": "galaxy galaxies galaxia",
    "computer": "computers computer computadora ordenador",
    "keyboard": "keyboard typing teclado",
    "robot": "robots robot robotics robótica",
    "server room": "servers servidor servidores datacenter",
    "circuit board": "microchip chips electronics semiconductor",
    "wind turbine": "turbine turbines windmill aerogenerador",
    "solar panels": "photovoltaic photovoltaics fotovoltaica",
    "microscope": "microscope microscopio",
    "laboratory": "laboratory laboratorio",
    "bicycle": "cycling bicycle bicicleta ciclismo",
    "chess": "chess ajedrez",
    "piano": "piano",
    "guitar": "guitar guitarra",
}
MAX_SIZE = 40 * 1024**2
AGENT = "Cutroom/0.10 (local video editor; https://github.com/LordVayron/cutroom)"
LICENSE = "https://creativecommons.org/publicdomain/zero/1.0/"


def enable(project_id):
    root = settings.storage_path / project_id
    root.mkdir(parents=True, exist_ok=True)
    (root / "stock.json").write_text('{"provider":"commons-cc0"}', encoding="utf8")


def enabled(project_id):
    return (settings.storage_path / project_id / "stock.json").is_file()


def topics(cues):
    terms = Counter(_tokens(" ".join(cue.text for cue in cues)))
    weights = Counter({name: sum(terms[t] for t in tags.split())
                       for name, tags in TOPICS.items()})
    return [name for name, score in weights.most_common(2) if score]


def candidate(page, topic):
    info = page["imageinfo"][0]
    meta = {k: v["value"] for k, v in info["extmetadata"].items()}
    if (meta.get("License") != "cc0" or meta.get("LicenseShortName") != "CC0"
            or meta.get("Restrictions") or not re.fullmatch(
                r"https?://creativecommons[.]org/publicdomain/zero/1[.]0/(deed[.]en)?",
                meta.get("LicenseUrl", ""))):
        return None
    url = urlsplit(info["url"])
    source = urlsplit(info["descriptionurl"])
    container = {"video/webm": "matroska", "video/ogg": "ogg"}.get(info["mime"])
    if (not container or url.scheme != "https" or url.netloc != "upload.wikimedia.org"
            or not url.path.startswith("/wikipedia/commons/")
            or source.scheme != "https" or source.netloc != "commons.wikimedia.org"
            or not source.path.startswith("/wiki/File:") or not 0 < info["size"] <= MAX_SIZE
            or not 480 <= min(info["width"], info["height"])
            or max(info["width"], info["height"]) > 4096):
        return None
    title = page["title"].removeprefix("File:").rsplit(".", 1)[0].replace("_", " ")
    words = set(_tokens(title))
    if not set(topic.split()) <= words or words.intersection({
        "movie", "film", "trailer", "interview", "lecture", "tutorial", "advertisement",
        "animation", "gameplay", "logo", "commercial", "presentation", "news",
    }):
        return None
    return dict(title=title[:180], source_url=info["descriptionurl"],
                url=info["url"], size=info["size"], container=container)


def search(client, topic):
    if topic not in TOPICS:
        raise ValueError("Unsupported stock topic")
    params = dict(action="query", format="json", formatversion="2", generator="search",
                  gsrsearch=topic+" filetype:video hastemplate:cc-zero", gsrnamespace=6,
                  gsrlimit=12, prop="imageinfo", iiprop="url|size|mime|extmetadata",
                  iiextmetadatafilter="LicenseShortName|LicenseUrl|License|Restrictions")
    response = client.get("https://commons.wikimedia.org/w/api.php?" + urlencode(params))
    response.raise_for_status()
    pages = response.json().get("query", {}).get("pages", [])
    for page in pages:
        try:
            item = candidate(page, topic)
        except (KeyError, IndexError, TypeError, ValueError, AttributeError):
            continue
        if item:
            yield item


def download(client, item, topic, root):
    key = hashlib.sha256((topic+":"+item["source_url"]).encode()).hexdigest()
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        raw = Path(tmp) / "original"
        video = Path(tmp) / "insert.mp4"
        started = time.monotonic()
        with client.stream("GET", item["url"]) as response, raw.open("wb") as target:
            response.raise_for_status()
            for block in response.iter_bytes(128*1024):
                if target.tell()+len(block) > MAX_SIZE or time.monotonic()-started > 30:
                    raise ValueError("Stock footage exceeded budget")
                target.write(block)
            if target.tell() != item["size"]:
                raise ValueError("Incomplete stock footage")
        duration = broll._normalize(raw, video, item["container"])
        record = dict(id=key, tags=TOPICS[topic], duration=duration, license_note="CC0 1.0",
                      source_url=item["source_url"], title=item["title"], license_url=LICENSE)
        metadata = Path(tmp) / "metadata.json"
        metadata.write_text(json.dumps(record), encoding="utf8")
        video.replace(broll.asset_path(key))
        metadata.replace(root / f"{key}.json")
        return record


def acquire(topic):
    if topic not in TOPICS:
        raise ValueError("Unsupported stock topic")
    root = broll.library()
    root.mkdir(parents=True, exist_ok=True)
    pointer = root / ("commons-" + topic.replace(" ", "-") + ".cache")
    if pointer.is_file() and time.time()-pointer.stat().st_mtime < 86400:
        key = pointer.read_text(encoding="utf8")
        if not key:
            return None
        if re.fullmatch("[0-9a-f]{64}", key) and broll.asset_path(key).is_file():
            info = broll.asset_path(key).with_suffix(".json")
            if info.exists():
                return json.loads(info.read_text(encoding="utf8"))
    if shutil.disk_usage(root).free < MAX_SIZE*4:
        return None
    record = None
    with httpx.Client(timeout=10, follow_redirects=False, headers={"User-Agent": AGENT}) as client:
        for item in search(client, topic):
            try:
                record = download(client, item, topic, root)
                break
            except (ValueError, subprocess.SubprocessError, cv2.error):
                continue
    temp = root / f"{uuid4().hex}.tmp"
    temp.write_text(record["id"] if record else "", encoding="utf8")
    temp.replace(pointer)
    return record


def discover(cues, start, ranges, items):
    if broll.plan(items, cues, start, ranges):
        return []
    for topic in topics(cues):
        probe = dict(id="0"*64, tags=TOPICS[topic], duration=8)
        if not broll.plan([probe], cues, start, ranges):
            continue
        try:
            match = acquire(topic)
        except (OSError, httpx.HTTPError, ValueError, TypeError, AttributeError):
            return []
        if match:
            return [match]
    return []
