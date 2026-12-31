"""Check that HarmonyOS rawfile assets match the Web source assets."""

from __future__ import annotations

import hashlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PAIRS = (
    (ROOT / "web" / "index.html", ROOT / "app/harmony/entry/src/main/resources/rawfile/index.html"),
    (ROOT / "web/data/latest.json", ROOT / "app/harmony/entry/src/main/resources/rawfile/latest.json"),
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    failed = False
    for source, target in PAIRS:
        if not source.exists() or not target.exists():
            print(f"SYNC_MISSING: {source} -> {target}")
            failed = True
        elif digest(source) != digest(target):
            print(f"SYNC_MISMATCH: {source} != {target}")
            failed = True
        else:
            print(f"SYNC_OK: {source.name}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
