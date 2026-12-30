"""
Reads scanned resumes and photos of resumes.

The reading happens in a separate process, for three reasons: it takes seconds of
heavy work that would freeze the site for everyone else, a damaged file can't crash
the app, and that process never sees the app's secrets.
"""

import glob
import os
import subprocess
import sys
from threading import BoundedSemaphore

MAX_PAGES = 4
MAX_PIXELS = 40_000_000  # about 6000 x 6600, larger than any phone photo of a page needs
TIMEOUT_SECONDS = 60
_slots = BoundedSemaphore(2)


def _language_data() -> str:
    """Folder with the English reading data, or an empty string."""
    folders = [os.getenv("TESSDATA_PREFIX", ""), *sorted(glob.glob("/usr/share/tesseract-ocr/*/tessdata"))]
    return next((f for f in folders if f and os.path.isfile(os.path.join(f, "eng.traineddata"))), "")


def read_scan(data: bytes, filetype: str) -> str:
    """The text in a scanned PDF or an image, or an empty string if it can't be read."""
    folder = _language_data()
    if not folder or not _slots.acquire(timeout=TIMEOUT_SECONDS):
        return ""
    try:
        result = subprocess.run(
            [sys.executable, os.path.abspath(__file__), filetype, folder],
            input=data, capture_output=True, timeout=TIMEOUT_SECONDS,
            env={"PATH": os.defpath, "OMP_THREAD_LIMIT": "1"},
        )
        return result.stdout.decode("utf-8", "ignore") if result.returncode == 0 else ""
    except subprocess.TimeoutExpired:
        return ""
    finally:
        _slots.release()


def _main() -> None:
    import resource

    import pymupdf

    filetype, folder = sys.argv[1:3]
    resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 ** 3, 2 * 1024 ** 3))
    data = sys.stdin.buffer.read()

    document = pymupdf.open(stream=data, filetype=filetype)
    pages = list(document.pages(0, min(MAX_PAGES, document.page_count)))
    # Check sizes before anything is unpacked: a small file can hold a gigantic picture.
    for page in pages:
        if filetype == "pdf":
            sizes = [(image[2], image[3]) for image in page.get_images(full=True)]
        else:
            sizes = [(image["width"], image["height"]) for image in page.get_image_info()]
        if any(w * h > MAX_PIXELS for w, h in sizes):
            sys.exit(1)
    if filetype != "pdf":
        document = pymupdf.open("pdf", document.convert_to_pdf())
        pages = list(document.pages())

    for page in pages:
        # Aim for a page about 2,000 dots wide, which is enough for small print.
        dpi = max(72, min(300, int(2000 * 72 / max(page.rect.width, 1))))
        text = page.get_text(textpage=page.get_textpage_ocr(dpi=dpi, full=True, tessdata=folder))
        sys.stdout.buffer.write(text.encode("utf-8", "ignore") + b"\n")


if __name__ == "__main__":
    _main()
