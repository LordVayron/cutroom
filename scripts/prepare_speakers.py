"""Fetch pinned optional CPU models into private application storage."""

import hashlib
import tempfile
import urllib.request
from pathlib import Path

FILES = {
    "speaker.onnx": (
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
        "speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx",
        "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b",
    ),
    "vad.onnx": (
        "https://raw.githubusercontent.com/snakers4/silero-vad/"
        "v5.1/src/silero_vad/data/silero_vad.onnx",
        "2623a2953f6ff3d2c1e61740c6cdb7168133479b267dfef114a4a3cc5bdd788f",
    ),
}


def prepare(root):
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as work:
        for name, (url, digest) in FILES.items():
            destination = root / name
            if destination.exists():
                if hashlib.sha256(destination.read_bytes()).hexdigest() != digest:
                    raise ValueError(f"Unexpected existing {name}. Preserving the file.")
                continue
            with urllib.request.urlopen(url, timeout=90) as response:
                data = response.read(32 * 1024**2)
            if hashlib.sha256(data).hexdigest() != digest:
                raise ValueError(f"Checksum failed for {name}")
            temporary = Path(work) / name
            temporary.write_bytes(data)
            temporary.replace(destination)


if __name__ == "__main__":
    prepare(Path(__file__).resolve().parents[1] / "storage" / "voice-models")
    print("Voice models verified.")
