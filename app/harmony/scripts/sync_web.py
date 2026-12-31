#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 web/index.html 同步到鸿蒙工程的 rawfile 目录（H5 单一来源）。

用法：python app/harmony/scripts/sync_web.py
"""

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]  # ashare-env-board/
SRC = ROOT / "web" / "index.html"
DST = Path(__file__).resolve().parents[1] / "entry" / "src" / "main" / "resources" / "rawfile" / "index.html"


def main():
    if not SRC.exists():
        raise SystemExit(f"未找到 {SRC}")
    DST.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SRC, DST)
    print(f"已同步 {SRC.relative_to(ROOT)} -> {DST.relative_to(ROOT.parents[1])} ({DST.stat().st_size} bytes)")

    # 同步最近一次行情快照，作为 App 首次启动/离线时的内置兜底数据
    snap_src = ROOT / "web" / "data" / "latest.json"
    if snap_src.exists():
        snap_dst = DST.parent / "latest.json"
        shutil.copyfile(snap_src, snap_dst)
        print(f"已同步兜底快照 {snap_src.relative_to(ROOT)} -> {snap_dst.relative_to(ROOT.parents[1])} ({snap_dst.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
