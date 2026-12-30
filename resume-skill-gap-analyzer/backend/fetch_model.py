"""
Downloads the language model used to spot skills described in other words.

The model is all-MiniLM-L6-v2 (Apache 2.0), in the copy Chroma publishes. The file must
match a known fingerprint, so a changed or damaged download is refused. Run once:

    python fetch_model.py
"""

import hashlib
import io
import sys
import tarfile
import urllib.request
from pathlib import Path

URL = "https://chroma-onnx-models.s3.amazonaws.com/all-MiniLM-L6-v2/onnx.tar.gz"
SHA256 = "913d7300ceae3b2dbc2c50d1de4baacab4be7b9380491c27fab7418616a16ec3"
FILES = ("model.onnx", "tokenizer.json")
MODEL_DIR = Path(__file__).resolve().parent / "models" / "all-MiniLM-L6-v2"


def main() -> None:
    if all((MODEL_DIR / name).is_file() for name in FILES):
        print("The model is already here.")
        return
    with urllib.request.urlopen(URL, timeout=120) as response:
        data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        sys.exit("The download does not match the expected fingerprint, so it was not used.")
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for name in FILES:
            (MODEL_DIR / name).write_bytes(archive.extractfile(f"onnx/{name}").read())
    print(f"Saved the model to {MODEL_DIR}")


if __name__ == "__main__":
    main()
