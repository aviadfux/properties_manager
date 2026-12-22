"""Keeps true what the CI's dependency audit relies on when it skips an advisory (docs/SECURITY.md §5)."""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
# ImageMath by name, or a way to reach it without naming it (the whole package, or everything from it).
IMAGE_MATH = re.compile(r"ImageMath|^\s*import\s+PIL\s*$|from\s+PIL\s+import\s+\*", re.M)


def test_the_app_never_uses_pillow_image_math():
    # CVE-2026-137940 is in ImageMath only; the audit skips it because nothing here can reach it.
    uses = [str(p.relative_to(APP)) for p in APP.rglob("*.py") if IMAGE_MATH.search(p.read_text(encoding="utf-8"))]
    assert uses == []
