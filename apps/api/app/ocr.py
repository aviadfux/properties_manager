"""Text recognition (OCR) for scanned PDF pages, on this computer only: Tesseract, a free program installed
next to the API (docs/RUNBOOK.md). A page's image goes to it through a pipe and the text comes back the same
way: no image or text is written to disk, and nothing is sent to any outside service.

Tesseract reads typed text; it does not read handwriting, and a poor scan gives mistakes — the screens say
the text was recognized, and a person checks every value before anything is saved.
"""

import shutil
import subprocess  # noqa: S404 — runs only the configured Tesseract program, with fixed arguments
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.config import get_settings
from app.core.pdf import OcrFailed

WINDOWS_DEFAULT = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")
PAGE_TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class OcrStatus:
    command: str | None
    version: str | None
    languages: tuple[str, ...]
    wanted: tuple[str, ...]

    @property
    def missing(self) -> tuple[str, ...]:
        return tuple(lang for lang in self.wanted if lang not in self.languages)

    @property
    def ready(self) -> bool:
        return bool(self.command and self.version and not self.missing)


def find_command(configured: str | None) -> str | None:
    if configured:
        return configured if Path(configured).is_file() or shutil.which(configured) else None
    return shutil.which("tesseract") or (str(WINDOWS_DEFAULT) if WINDOWS_DEFAULT.is_file() else None)


def _run(args: list[str], data: bytes | None = None, timeout: float = 30) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(args, input=data, capture_output=True, timeout=timeout, check=False)  # noqa: S603 — fixed arguments


@lru_cache(maxsize=4)
def _status(configured: str | None, languages: str) -> OcrStatus:
    wanted = tuple(lang for lang in languages.split("+") if lang)
    command = find_command(configured)
    if not command:
        return OcrStatus(None, None, (), wanted)
    try:
        version = _run([command, "--version"]).stdout.decode("utf-8", "replace").splitlines()[0].strip()
        listed = _run([command, "--list-langs"]).stdout.decode("utf-8", "replace").splitlines()[1:]
    except (OSError, IndexError, subprocess.TimeoutExpired):
        return OcrStatus(command, None, (), wanted)
    return OcrStatus(command, version, tuple(line.strip() for line in listed if line.strip()), wanted)


def status() -> OcrStatus:
    """Whether Tesseract is installed with the languages needed. Kept after the first call: restart the API after
    installing it."""
    s = get_settings()
    return _status(s.ocr_command, s.ocr_languages)


def recognize_with(command: str, languages: str) -> Callable[[bytes], str]:
    def recognize(png: bytes) -> str:
        try:
            done = _run([command, "stdin", "stdout", "-l", languages, "--psm", "3"], png, timeout=PAGE_TIMEOUT_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise OcrFailed(type(e).__name__) from None
        if done.returncode != 0:
            raise OcrFailed(f"exit code {done.returncode}")  # never its output, which could hold the document's text
        return done.stdout.decode("utf-8", "replace")

    return recognize


def recognizer() -> Callable[[bytes], str] | None:
    """Reads the text of a page image (PNG), or None when Tesseract or a language is missing."""
    st = status()
    if not st.ready or not st.command:
        return None
    return recognize_with(st.command, "+".join(st.wanted))
