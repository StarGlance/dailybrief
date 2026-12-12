"""Regenerate manifest.json (production file list + SHA-256 + bytes)."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
# Runtime files only: release files (README, CHANGELOG, SECURITY, tools/,
# .github/, examples/, tests/) are shipped but never listed.
PRODUCTION_DIRS = ("agents", "assets", "references", "scripts")
PRODUCTION_FILES = ("LICENSE", "SKILL.md", "VERSION")


def production_files(root: Path) -> List[Path]:
    found: List[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        parts = path.relative_to(root).parts
        if any(part == "__pycache__" or part.startswith(".") for part in parts):
            continue
        if len(parts) > 1 and parts[0] in PRODUCTION_DIRS:
            found.append(path)
        elif len(parts) == 1 and parts[0] in PRODUCTION_FILES:
            found.append(path)
    return found


def build(root: Path, generated_at: str = "") -> Dict[str, object]:
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    files = []
    for path in production_files(root):
        data = path.read_bytes()
        files.append(
            {
                "path": path.relative_to(root).as_posix(),
                "sha256": hashlib.sha256(data).hexdigest(),
                "bytes": len(data),
            }
        )
    manifest = {
        "name": "news-summary",
        "display_name": "信息总结",
        "version": version,
        "license": "MIT",
        "author": "StarGlance",
        "python": ">=3.8",
        "generated_at": generated_at or date.today().isoformat(),
        "file_count": len(files),
        "files": files,
    }
    (root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="重建 manifest.json")
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--date", default="", help="generated_at 覆盖值，默认今天")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    root = Path(args.root).expanduser().resolve()
    if not (root / "VERSION").is_file():
        print("找不到 VERSION：%s" % root, file=sys.stderr)
        return 2
    manifest = build(root, args.date)
    print(
        "manifest=%s files=%d version=%s"
        % (root / "manifest.json", manifest["file_count"], manifest["version"])
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
