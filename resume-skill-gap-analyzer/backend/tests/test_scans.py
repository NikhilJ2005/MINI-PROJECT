"""Scanned resumes and photos, read in a separate process."""

import struct
import sys
import zlib
from pathlib import Path

import pymupdf
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from modules import ocr  # noqa: E402
from modules.resume_parser import ResumeParser  # noqa: E402

TEXT = "Asha Verma\nasha@example.com\n\nEXPERIENCE\nBuilt payment services in Python and Docker.\n"

needs_language_data = pytest.mark.skipif(
    not ocr._language_data(), reason="install tesseract-ocr-eng to run these")


@pytest.fixture(scope="module")
def parser():
    return ResumeParser()


def picture(kind="png"):
    page = pymupdf.open().new_page()
    page.insert_textbox(pymupdf.Rect(50, 50, 550, 700), TEXT, fontsize=12)
    return page.get_pixmap(dpi=150).tobytes(kind)


def scanned_pdf():
    document = pymupdf.open()
    page = document.new_page()
    page.insert_image(page.rect, stream=picture())
    return document.tobytes()


@needs_language_data
@pytest.mark.parametrize("name,data", [
    ("scan.pdf", scanned_pdf), ("photo.png", picture), ("photo.JPG", lambda: picture("jpg")),
])
def test_scans_and_photos_are_read_and_marked(parser, name, data):
    text, scanned = parser.read_file(data(), name)
    assert scanned and "Asha Verma" in text and "Python and Docker" in text


def test_normal_pdfs_are_not_treated_as_scans(parser, monkeypatch):
    monkeypatch.setattr("modules.resume_parser.read_scan", lambda *a: pytest.fail("not needed"))
    document = pymupdf.open()
    document.new_page().insert_textbox(pymupdf.Rect(50, 50, 550, 700), TEXT)
    assert parser.read_file(document.tobytes(), "a.pdf")[1] is False


def huge_png():
    """A tiny file that claims to be 60,000 x 60,000 pixels."""
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 60000, 60000, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\0" * 1000)) + chunk(b"IEND", b""))


@pytest.mark.parametrize("name,data", [("a.png", huge_png()), ("a.jpg", b"junk"), ("a.pdf", b"%PDF junk")])
def test_bad_files_give_a_clear_message(parser, name, data):
    with pytest.raises(ValueError, match="could not find any text"):
        parser.read_file(data, name)


def test_the_reader_never_sees_secrets_and_is_stopped_when_slow(monkeypatch):
    seen = {}

    def run(*args, **kwargs):
        seen.update(kwargs)
        raise ocr.subprocess.TimeoutExpired("ocr", 1)
    monkeypatch.setenv("GROQ_API_KEY", "secret")
    monkeypatch.setattr(ocr, "_language_data", lambda: "/data")
    monkeypatch.setattr(ocr.subprocess, "run", run)
    assert ocr.read_scan(b"x", "png") == ""
    assert "GROQ_API_KEY" not in seen["env"] and seen["timeout"] == ocr.TIMEOUT_SECONDS
    assert ocr.read_scan(b"x", "png") == ""  # the slot was given back
