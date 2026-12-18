#!/usr/bin/env python3
"""Generate manifest.json: version + sha256 for every production file."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

SKILL_ROOT = Path(__file__).resolve().parent.parent
INCLUDE_DIRS = ("scripts", "assets/template", "references", "agents")
INCLUDE_FILES = ("SKILL.md", "README.md", "CHANGELOG.md", "SECURITY.md", "LICENSE", "VERSION")
SKIP_PARTS = ("__pycache__",)
SKIP_SUFFIX = (".pyc", ".pyo")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect() -> List[Path]:
    rows: List[Path] = []
    for name in INCLUDE_DIRS:
        folder = SKILL_ROOT / name
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*")):
            if not path.is_file():
                continue
            if any(part in SKIP_PARTS for part in path.parts):
                continue
            if path.suffix in SKIP_SUFFIX:
                continue
            rows.append(path)
    for name in INCLUDE_FILES:
        path = SKILL_ROOT / name
        if path.is_file():
            rows.append(path)
    return rows


def sort_key(path: Path) -> Tuple[str, str]:
    """Platform-independent order for manifest entries.

    Path objects compare case-insensitively on Windows but case-sensitively
    on Linux/macOS. Sort by the relative POSIX path instead so every runner
    writes a byte-identical manifest.json.
    """
    rel = path.relative_to(SKILL_ROOT).as_posix()
    return (rel.lower(), rel)


def main() -> int:
    version = (SKILL_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    files = []
    for path in sorted(collect(), key=sort_key):
        rel = path.relative_to(SKILL_ROOT).as_posix()
        files.append({"path": rel, "sha256": sha256(path), "bytes": path.stat().st_size})
    manifest: Dict[str, Any] = {
        "name": "dailybrief",
        "version": version,
        "file_count": len(files),
        "files": files,
    }
    target = SKILL_ROOT / "manifest.json"
    # Explicit LF: a Windows CRLF write would break manifest hash checks.
    text = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    with target.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    print("manifest.json: %d 个文件，版本 %s" % (len(files), version))
    return 0


if __name__ == "__main__":
    sys.exit(main())
