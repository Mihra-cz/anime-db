"""Deployment information baked into the app image."""

from pathlib import Path
import re


BUILD_REVISION_FILE = Path("/app/.build-sha")


def read_build_revision(path: Path = BUILD_REVISION_FILE) -> str | None:
    try:
        revision = path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None
    return revision if re.fullmatch(r"[0-9a-f]{40}", revision) else None
