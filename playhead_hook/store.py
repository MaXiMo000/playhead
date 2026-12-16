"""Where recordings live, and the one function that writes them.

Recordings never go inside the project being recorded. They go to a
per-user data directory (PLAYHEAD_HOME, or the platform's usual place),
created owner-only and holding a `.gitignore` of `*`, so git ignores it
even when that directory sits inside a repository (a dotfiles home, or a
PLAYHEAD_HOME pointed into a project).

    <home>/pending/<tool_use_id>.json   a call's start, until it finishes
    <home>/events/<tool_use_id>.json    finished events, until playhead-sync uploads them
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys

from .privacy import clean


def home() -> pathlib.Path:
    configured = os.environ.get("PLAYHEAD_HOME")
    if configured:
        return pathlib.Path(configured).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or pathlib.Path.home() / "AppData" / "Local"
    elif sys.platform == "darwin":
        base = pathlib.Path.home() / "Library" / "Application Support"
    else:
        base = os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share"
    return pathlib.Path(base) / "playhead"


def spool_dir(name: str) -> pathlib.Path:
    root = home()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    ignore = root / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    directory = root / name
    directory.mkdir(mode=0o700, exist_ok=True)
    return directory


def record_path(directory: pathlib.Path, record_id: str) -> pathlib.Path:
    """`<id>.json` inside `directory`: an id is reduced to a plain file name,
    so a crafted tool_use_id can't write outside the spool."""
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", record_id).lstrip(".") or "_"
    return directory / f"{name}.json"


def write(directory: pathlib.Path, record_id: str, record: dict) -> pathlib.Path:
    """Writes `record` after privacy.clean(): nothing reaches disk unredacted."""
    path = record_path(directory, record_id)
    path.write_text(json.dumps(clean(record)), encoding="utf-8")
    return path
