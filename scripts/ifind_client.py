#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""iFinD（同花顺数据接口）本地连接封装（可选数据源，不影响免费源 collect.py）。

登录方式（二选一）：
  1. 先在 bin 目录的 SuperCommand.exe 登录账号，此处 username/password 留空时尝试继承本机会话；
  2. 在 config/ifind.local.json 填入 username、password（该文件已加入 .gitignore），或用环境变量 IFIND_USER / IFIND_PASS。

注意：iFinDPy.py 内部写死了通过当前 Python purelib 下的 iFinDPy.pth 查找 ShellExport.dll，
本模块会在导入前自动确保该 .pth 指向正确的 bin/x64 目录。
"""

import json
import os
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config" / "ifind.local.json"
DEFAULT_SDK_DIR = r"F:\workbuddy\THSDataInterface_Windows_20261201\THSDataInterface_Windows\bin\x64"

_DLL_COOKIES = []  # 保持 add_dll_directory 句柄存活，避免被 GC 后 DLL 搜索路径失效


def load_config():
    cfg = {}
    if CONFIG_FILE.exists():
        try:
            cfg = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - 配置损坏时给出可定位的错误
            raise RuntimeError(f"iFinD 配置文件解析失败：{CONFIG_FILE}（{exc}）") from exc
    sdk_dir = Path(cfg.get("sdk_dir") or os.environ.get("IFIND_SDK_DIR") or DEFAULT_SDK_DIR)
    username = os.environ.get("IFIND_USER") or cfg.get("username") or ""
    password = os.environ.get("IFIND_PASS") or cfg.get("password") or ""
    return sdk_dir, username, password


def load_ifindpy():
    sdk_dir, _, _ = load_config()
    sdk_dir = sdk_dir.resolve()
    dll_path = sdk_dir / "ShellExport.dll"
    if not dll_path.exists():
        raise RuntimeError(f"未找到 iFinD 动态库：{dll_path}（请检查 config/ifind.local.json 的 sdk_dir）")

    # iFinDPy.py 从当前解释器 purelib 下的 iFinDPy.pth 读取 dll 所在目录
    purelib = Path(sysconfig.get_paths()["purelib"])
    pth = purelib / "iFinDPy.pth"
    expected = str(sdk_dir)
    existing = pth.read_text(encoding="utf-8").strip() if pth.exists() else ""
    if existing.replace("/", "\\").rstrip("\\") != expected.replace("/", "\\").rstrip("\\"):
        pth.parent.mkdir(parents=True, exist_ok=True)
        pth.write_text(expected + "\n", encoding="utf-8")

    if hasattr(os, "add_dll_directory"):
        _DLL_COOKIES.append(os.add_dll_directory(str(sdk_dir)))
    sys.path.insert(0, str(sdk_dir))
    import iFinDPy  # noqa: E402
    return iFinDPy


def connect():
    """返回已登录的 iFinDPy 模块；登录失败抛出 RuntimeError。"""
    mod = load_ifindpy()
    _, username, password = load_config()
    code = mod.THS_iFinDLogin(username, password)
    if code not in (0, -201):
        raise RuntimeError(
            f"iFinD 登录失败（errorcode={code}: {mod.THS_GetErrorInfo(code)}）。"
            "请先打开 SuperCommand.exe 登录试用账号，或在 config/ifind.local.json 填入账号密码。"
        )
    return mod


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    try:
        api = connect()
    except Exception as exc:  # noqa: BLE001
        print("连接自检未通过：", exc)
        sys.exit(1)

    st = api.THS_DataStatistics(True)
    raw = st.decode("utf-8", "ignore") if isinstance(st, bytes) else str(st)
    print("登录成功。流量统计：", raw)

    # 最小样例：单只股票实时行情（验证实时行情权限）
    q = api.THS_RealtimeQuotes("300033.SZ", "name;latest;changeRatio;amount", outflag=True)
    print("实时行情样例（300033.SZ）：", q)
