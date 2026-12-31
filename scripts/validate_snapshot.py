"""Validate the minimum data contract consumed by the Web and HarmonyOS clients."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "web" / "data" / "latest.json"


def require(mapping: dict, key: str, where: str) -> object:
    if key not in mapping:
        raise ValueError(f"{where} 缺少字段 {key}")
    return mapping[key]


def number(value: object, where: str, *, minimum: float | None = None,
           maximum: float | None = None) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{where} 必须是数字")
    if not math.isfinite(float(value)):
        raise ValueError(f"{where} 必须是有限数字")
    if minimum is not None and value < minimum:
        raise ValueError(f"{where} 不能小于 {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{where} 不能大于 {maximum}")


def validate(payload: object) -> None:
    if not isinstance(payload, dict):
        raise ValueError("latest.json 顶层必须是对象")
    for key in ("as_of", "fetched_at", "market_state", "indices", "limitup"):
        require(payload, key, "顶层")
    if payload.get("data_source") not in {"free", "ifind"}:
        raise ValueError("data_source 必须是 free 或 ifind")
    number(require(payload, "fetched_ts", "顶层"), "fetched_ts", minimum=0)
    if not isinstance(payload["indices"], list) or not payload["indices"]:
        raise ValueError("indices 必须是非空数组")
    for index, item in enumerate(payload["indices"]):
        if not isinstance(item, dict):
            raise ValueError(f"indices[{index}] 必须是对象")
        for key in ("name", "code"):
            require(item, key, f"indices[{index}]")
        for key in ("close", "pct", "amount_yi"):
            if key in item and item[key] is not None:
                number(item[key], f"indices[{index}].{key}")
    limitup = payload["limitup"]
    if not isinstance(limitup, dict):
        raise ValueError("limitup 必须是对象")
    for key in ("count", "broken", "limitdown", "stocks"):
        require(limitup, key, "limitup")
    for key in ("count", "broken", "limitdown"):
        number(limitup[key], f"limitup.{key}", minimum=0)
    if not isinstance(limitup["stocks"], list):
        raise ValueError("limitup.stocks 必须是数组")
    for index, item in enumerate(limitup["stocks"]):
        if not isinstance(item, dict):
            raise ValueError(f"limitup.stocks[{index}] 必须是对象")
        for key in ("name", "code"):
            require(item, key, f"limitup.stocks[{index}]")
        for key in ("boards", "pct", "turnover"):
            if key in item and item[key] is not None:
                number(item[key], f"limitup.stocks[{index}].{key}")
    warnings = payload.get("warnings", [])
    if not isinstance(warnings, list) or not all(isinstance(x, str) for x in warnings):
        raise ValueError("warnings 必须是字符串数组")


def main() -> int:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else SNAPSHOT
    try:
        validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"SNAPSHOT_INVALID: {exc}")
        return 1
    print(f"SNAPSHOT_OK: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
