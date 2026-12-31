#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A股环境看板 · 同花顺 iFinD（问财 + 行情接口）采集脚本（可选增强源）

用法：
  python scripts/collect_ifind.py              # 用 iFinD 采集并写入 web/data；失败自动回退免费源 collect.py
  python scripts/collect_ifind.py --dry-run    # 只采集并打印摘要，不写文件
  python scripts/collect_ifind.py --no-fallback

口径说明：
  - 涨停/炸板/跌停均剔除 ST/*ST，与原站（东财池）口径一致；剔除数量记录在 limitup.st_filtered。
  - 全市场为沪深 A 股（不含北交所），涨跌幅用「涨跌幅:前复权」，行业为同花顺一级行业。
  - 指数与两市成交额来自 iFinD 实时行情；20 日均额来自 iFinD 日线历史 + 本地历史合并。
  - 两融余额、昨日涨停表现仍走免费公开源，失败只记 warning 不阻塞。

额度实测（2026-12 试用账号）：
  - RQ 实时行情按「代码数 × 字段数」计 dataVol：4 指数 × 3 字段 = 12
  - HQ 历史行情：2 指数 × 约 35 交易日 × 1 字段 ≈ 70
  - 问财 WCQuery：全市场 5220 只 × 6 列 ≈ 3.1 万；涨停/炸板/跌停各几百
  - 单次采集约 3.3 万 dataVol；建议交易时段每 30 分钟跑一次（8 次/日 ≈ 26 万/日），
    试用账号行情额度 750 万，约可覆盖 28 个交易日。每次消耗记录在 config/ifind_usage.local.json。
"""

import json
import os
import sys
from datetime import datetime, timedelta

import collect
import ifind_client

IFIND_INDICES = [
    ("000001.SH", "上证指数"),
    ("399001.SZ", "深证成指"),
    ("399006.SZ", "创业板指"),
    ("000300.SH", "沪深300"),
]

USAGE_FILE = collect.ROOT / "config" / "ifind_usage.local.json"


def is_st(name):
    return "ST" in str(name).upper()


def fnum(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def pad(seq, n, default=None):
    seq = list(seq)
    return seq + [default] * (n - len(seq))


def hms(text):
    s = str(text or "")
    return s[11:19] if len(s) >= 19 else "—"


def bracket_date(tb, prefix):
    """从「涨停[20261225]」这类列名中还原日期 2026-12-25。"""
    for k in tb:
        if k.startswith(prefix + "["):
            raw = k[len(prefix) + 1:-1]
            if len(raw) == 8 and raw.isdigit():
                return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    return None


def col(tb, *prefixes):
    for p in prefixes:
        for k in tb:
            if k == p or k.startswith(p + "["):
                return tb[k]
    return []


def wc(api, query, usage):
    """执行一次问财查询，返回 (table, data_vol)。"""
    res = api.THS_WCQuery(query, "stock", format="format:json")
    raw = res.data.decode("gb18030", "ignore") if isinstance(res.data, bytes) else str(res.data)
    obj = json.loads(raw)
    if obj.get("errorcode") != 0:
        raise RuntimeError(f"问财查询失败（{obj.get('errorcode')}: {obj.get('errmsg')}）")
    usage["calls"] += 1
    usage["data_vol"] += int(obj.get("dataVol") or 0)
    tables = obj.get("tables") or []
    return ((tables[0].get("table") or {}) if tables else {}), int(obj.get("dataVol") or 0)


# ---------- 指数与成交额 ----------

def fetch_indices(api, usage):
    codes = ",".join(c for c, _ in IFIND_INDICES)
    raw = api.THS_RealtimeQuotes(codes, "latest;changeRatio;amount", "", outflag=True)
    usage["calls"] += 1
    d = json.loads(raw.decode("utf-8", "ignore") if isinstance(raw, bytes) else raw)
    if d.get("errorcode") != 0:
        raise RuntimeError(f"指数实时行情失败（{d.get('errorcode')}: {d.get('errmsg')}）")
    usage["data_vol"] += int(d.get("dataVol") or 0)
    got = {}
    for t in d.get("tables") or []:
        tb = t.get("table") or {}
        got[t.get("thscode")] = {
            "price": (tb.get("latest") or [None])[0],
            "pct": (tb.get("changeRatio") or [None])[0],
            "amount_yi": round((fnum((tb.get("amount") or [0])[0], 0.0) or 0.0) / 1e8, 1),
            "time": (t.get("time") or [""])[0],
        }
    if "000001.SH" not in got or "399001.SZ" not in got:
        raise RuntimeError("缺少上证或深证成指行情")
    return got


def fetch_index_history(api, usage, as_of):
    end = datetime.strptime(as_of, "%Y-%m-%d")
    start = (end - timedelta(days=55)).strftime("%Y-%m-%d")
    raw = api.THS_HistoryQuotes(
        "000001.SH,399001.SZ", "amount",
        "Interval:D,CPS:1,baseDate:1900-01-01,fill:Previous", start, as_of, outflag=True)
    usage["calls"] += 1
    d = json.loads(raw.decode("utf-8", "ignore") if isinstance(raw, bytes) else raw)
    if d.get("errorcode") != 0:
        raise RuntimeError(f"{d.get('errorcode')}: {d.get('errmsg')}")
    usage["data_vol"] += int(d.get("dataVol") or 0)
    days = {}
    for t in d.get("tables") or []:
        amts = (t.get("table") or {}).get("amount") or []
        for day, amt in zip(t.get("time") or [], amts):
            val = fnum(amt)
            if val is not None:
                key = str(day)[:10]
                days[key] = days.get(key, 0.0) + val / 1e8
    return days


# ---------- 问财：涨停 / 炸板 / 跌停 / 全市场 ----------

def fetch_zt(api, usage):
    tb, _ = wc(
        api,
        "今日涨停，连续涨停天数，首次涨停时间，最终涨停时间，涨停开板次数，涨停封单额，"
        "涨停原因类别，所属同花顺一级行业，最新涨跌幅，换手率，流通市值，成交额",
        usage,
    )
    codes = col(tb, "股票代码")
    n = len(codes)
    names = pad(col(tb, "股票简称"), n, "")
    boards = pad(col(tb, "连续涨停天数"), n)
    firsts = pad(col(tb, "首次涨停时间"), n, "")
    lasts = pad(col(tb, "最终涨停时间"), n, "")
    opens = pad(col(tb, "涨停开板次数"), n)
    seals = pad(col(tb, "涨停封单额"), n)
    reasons = pad(col(tb, "涨停原因类别"), n, "")
    sectors = pad(col(tb, "所属同花顺一级行业"), n, "—")
    pcts = pad(col(tb, "涨跌幅:前复权", "最新涨跌幅"), n)
    turns = pad(col(tb, "换手率"), n)
    floats = pad(col(tb, "a股市值(不含限售股)", "流通市值"), n)
    amts = pad(col(tb, "成交额"), n)

    rows, st_count = [], 0
    for code, name, b, f, l, o, seal, reason, sec, pct, turn, flt, amt in zip(
            codes, names, boards, firsts, lasts, opens, seals, reasons, sectors, pcts, turns, floats, amts):
        name = str(name or "")
        if is_st(name):
            st_count += 1
            continue
        rows.append({
            "code": str(code).split(".")[0],
            "name": name,
            "pct": collect.round2(fnum(pct)),
            "boards": int(fnum(b, 1) or 1),
            "first_seal": hms(f),
            "last_seal": hms(l),
            "open_times": int(fnum(o, 0) or 0),
            "sealed_yi": collect.round2((fnum(seal, 0.0) or 0.0) / 1e8),
            "float_yi": collect.round2((fnum(flt, 0.0) or 0.0) / 1e8),
            "turnover": collect.round2(fnum(turn)),
            "amount_yi": collect.round2((fnum(amt, 0.0) or 0.0) / 1e8),
            "sector": str(sec or "—"),
            "reason": str(reason or "—"),
        })
    rows.sort(key=lambda r: (-r["boards"], r["first_seal"]))
    return rows, st_count


def fetch_zb(api, usage):
    tb, _ = wc(api, "今日炸板，所属同花顺一级行业，最新涨跌幅", usage)
    names = col(tb, "股票简称")
    return sum(1 for n in names if not is_st(n)), sum(1 for n in names if is_st(n))


def fetch_dt(api, usage):
    tb, _ = wc(api, "今日跌停，连续跌停天数，所属同花顺一级行业，最新涨跌幅", usage)
    names = col(tb, "股票简称")
    return sum(1 for n in names if not is_st(n)), sum(1 for n in names if is_st(n))


def fetch_all_market(api, usage):
    tb, _ = wc(api, "全部A股，最新涨跌幅，成交额，所属同花顺一级行业", usage)
    codes = col(tb, "股票代码")
    n = len(codes)
    names = pad(col(tb, "股票简称"), n, "")
    pcts = pad(col(tb, "涨跌幅:前复权", "最新涨跌幅"), n)
    amts = pad(col(tb, "成交额"), n, 0)
    secs = pad(col(tb, "所属同花顺一级行业"), n, "未分类")
    stocks = []
    for code, name, pct, amt, sec in zip(codes, names, pcts, amts, secs):
        code = str(code).split(".")[0]
        p = fnum(pct)
        if p is None or code.startswith(("4", "8", "92")):  # 排除北交所，与东财全市场口径一致
            continue
        stocks.append({
            "code": code,
            "name": str(name or ""),
            "pct": p,
            "amount": fnum(amt, 0.0) or 0.0,
            "sector": str(sec or "未分类"),
        })
    if len(stocks) < 1000:
        raise RuntimeError(f"iFinD 全市场快照数量异常：{len(stocks)}")
    return stocks


def fetch_prev_limitup(api, usage, stocks, zt_codes):
    tb, _ = wc(api, "昨日涨停，所属同花顺一级行业", usage)
    codes = col(tb, "股票代码")
    names = pad(col(tb, "股票简称"), len(codes), "")
    prev_date = bracket_date(tb, "涨停")
    pct_map = {s["code"]: s["pct"] for s in stocks}
    prev_codes = [str(c).split(".")[0] for c, n in zip(codes, names) if not is_st(n)]
    vals = [pct_map[c] for c in prev_codes if c in pct_map]
    if not vals:
        return None
    big_loss = sum(1 for v in vals if v <= -5)
    promoted = sum(1 for c in prev_codes if c in zt_codes)
    return {
        "date": prev_date,
        "sample": len(vals),
        "avg_pct": round(sum(vals) / len(vals), 2),
        "up_ratio": round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1),
        "big_loss": big_loss,
        "big_loss_ratio": round(big_loss / len(vals) * 100, 1),
        "promoted": promoted,
        "promotion_rate": round(promoted / len(vals) * 100, 1),
    }


# ---------- 主流程 ----------

def build_snapshot(now, api):
    warnings = []
    usage = {"calls": 0, "data_vol": 0}

    idx_raw = fetch_indices(api, usage)
    ts = str(idx_raw["000001.SH"]["time"])  # 2026-12-28 16:00:58
    if len(ts) < 16 or ts[4] != "-" or ts[7] != "-":
        raise RuntimeError(f"iFinD 指数行情时间异常：{ts!r}")
    as_of, as_of_time = ts[:10], ts[:16]

    indices = [
        {
            "name": name,
            "code": code.split(".")[0],
            "close": collect.round2(fnum((idx_raw.get(code) or {}).get("price"))),
            "pct": collect.round2(fnum((idx_raw.get(code) or {}).get("pct"))),
            "amount_yi": (idx_raw.get(code) or {}).get("amount_yi"),
        }
        for code, name in IFIND_INDICES
    ]

    turnover_total = round(idx_raw["000001.SH"]["amount_yi"] + idx_raw["399001.SZ"]["amount_yi"], 1)

    hist = collect.load_history()
    hist_dirty = False
    try:
        for day, amount in fetch_index_history(api, usage, as_of).items():
            hist[day] = round(amount, 1)
            hist_dirty = True
    except Exception as exc:  # noqa: BLE001 - 历史回填失败时用本地历史兜底
        warnings.append(f"iFinD 成交额历史回填失败（使用本地历史，{collect.brief(exc)}）")
    if hist.get(as_of) != turnover_total:
        hist[as_of] = turnover_total
        hist_dirty = True

    turnover = collect.build_turnover(hist, as_of, turnover_total)

    # 全市场（非关键：失败时仅缺涨跌分布与行业）
    stocks = []
    try:
        stocks = fetch_all_market(api, usage)
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"iFinD 全市场快照暂不可用（{collect.brief(exc)}）")
    breadth = collect.build_breadth(stocks, False, "同花顺问财") if stocks else None
    sectors = collect.build_sectors(stocks, False) if stocks else []

    # 涨停 / 炸板 / 跌停（核心口径）
    zt_rows, zt_st = fetch_zt(api, usage)
    broken, zb_st = fetch_zb(api, usage)
    limitdown, dt_st = fetch_dt(api, usage)

    limits = len(zt_rows)
    zt_codes = {r["code"] for r in zt_rows}
    if limits == 0 and broken == 0 and limitdown == 0:
        warnings.append("涨跌停池返回为空（可能接口限流或非交易日）")
    seal_rate = round(limits / (limits + broken) * 100, 1) if limits + broken else None
    boards_hist = {}
    for r in zt_rows:
        boards_hist[str(r["boards"])] = boards_hist.get(str(r["boards"]), 0) + 1
    limitup = {
        "count": limits,
        "broken": broken,
        "limitdown": limitdown,
        "seal_rate": seal_rate,
        "max_board": max((r["boards"] for r in zt_rows), default=0),
        "lianban": sum(1 for r in zt_rows if r["boards"] >= 2),
        "first_board": sum(1 for r in zt_rows if r["boards"] == 1),
        "boards_hist": boards_hist,
        "stocks": zt_rows,
        "source": "同花顺问财",
        "st_filtered": {"limitup": zt_st, "broken": zb_st, "limitdown": dt_st},
    }

    prev_limitup = None
    if stocks:
        try:
            prev_limitup = fetch_prev_limitup(api, usage, stocks, zt_codes)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"昨日涨停表现暂不可用（{collect.brief(exc)}）")

    margin = None
    try:
        margin = collect.fetch_margin()
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"两融余额暂不可用（{collect.brief(exc)}）")

    flags = collect.build_flags(turnover, limitup, prev_limitup)

    state, label = collect.market_state(now, as_of)

    snapshot = {
        "format": 1,
        "data_source": "ifind",
        "as_of": as_of,
        "as_of_time": as_of_time,
        "fetched_at": now.strftime("%Y-%m-%d %H:%M:%S %z"),
        "fetched_ts": int(now.timestamp()),
        "market_state": state,
        "market_state_label": label,
        "is_final": state in ("closed", "holiday"),
        "indices": indices,
        "breadth": breadth,
        "turnover": turnover,
        "limitup": limitup,
        "prev_limitup": prev_limitup,
        "margin": margin,
        "sectors": sectors,
        "flags": flags,
        "warnings": warnings,
    }
    return snapshot, hist, hist_dirty, usage


def save_usage(usage, now):
    try:
        data = json.loads(USAGE_FILE.read_text(encoding="utf-8")) if USAGE_FILE.exists() else {}
    except Exception:  # noqa: BLE001
        data = {}
    days = data.get("days") or {}
    day = now.strftime("%Y-%m-%d")
    cur = days.get(day) or {"runs": 0, "calls": 0, "data_vol": 0}
    cur["runs"] += 1
    cur["calls"] += usage["calls"]
    cur["data_vol"] += usage["data_vol"]
    days[day] = cur
    payload = {
        "updated_at": now.strftime("%Y-%m-%d %H:%M:%S"),
        "total_calls": int(data.get("total_calls") or 0) + usage["calls"],
        "total_data_vol": int(data.get("total_data_vol") or 0) + usage["data_vol"],
        "days": dict(sorted(days.items())),
    }
    collect.write_json(USAGE_FILE, payload)


def print_summary(snap, usage, dry):
    br, lu, to = snap["breadth"], snap["limitup"], snap["turnover"]
    print(f"[{snap['fetched_at']}] 行情日 {snap['as_of']} · {snap['market_state_label']} · 数据源 iFinD")
    if br:
        print(f"  涨跌 {br['up']}/{br['down']} 平 {br['flat']} 中位 {br['median_pct']}% ({br['source']})")
    print(f"  涨停 {lu['count']} 炸板 {lu['broken']} 跌停 {lu['limitdown']} 封板率 {lu['seal_rate']}% 最高 {lu['max_board']} 板")
    print(f"  成交 {to['total_yi']} 亿 较上日 {to['chg_pct']}% 20日均 {to['ratio_ma20']}%")
    if snap["prev_limitup"]:
        p = snap["prev_limitup"]
        print(f"  昨涨停今日 均涨 {p['avg_pct']}% 晋级率 {p['promotion_rate']}%")
    if snap["margin"]:
        print(f"  两融 {snap['margin']['balance_yi']} 亿 ({snap['margin']['date']})")
    print(f"  iFinD 本次调用 {usage['calls']} 次，dataVol {usage['data_vol']}"
          + ("（dry-run，未写文件）" if dry else ""))
    if snap["warnings"]:
        print("  警告:")
        for w in snap["warnings"]:
            print("   -", w)


def main():
    args = set(sys.argv[1:])
    dry = "--dry-run" in args
    fallback = "--no-fallback" not in args
    now = datetime.now(collect.TZ)

    if os.environ.get("IFIND_ENABLED", "1").strip().lower() in {"0", "false", "no", "off"}:
        print("iFinD 已通过 IFIND_ENABLED 禁用，使用免费公开源")
        if dry:
            print("（--dry-run 模式不执行免费源回退写入）")
            return 0
        return collect.main(fallback_reason="IFIND_ENABLED 已禁用")

    try:
        api = ifind_client.connect()
        try:
            snap, hist, hist_dirty, usage = build_snapshot(now, api)
        finally:
            try:
                api.THS_iFinDLogout()
            except Exception:  # noqa: BLE001
                pass
    except Exception as exc:  # noqa: BLE001 - 登录/核心接口失败统一回退
        print(f"iFinD 采集失败：{exc}")
        if not fallback:
            return 1
        if dry:
            print("（--dry-run 模式不执行回退写入）")
            return 1
        print("→ 自动回退免费公开源（scripts/collect.py）")
        return collect.main(fallback_reason=collect.brief(exc))

    if not dry:
        collect.write_json(collect.DATA_DIR / "latest.json", snap)
        if snap["is_final"]:
            collect.write_json(collect.DAILY_DIR / f"{snap['as_of']}.json", snap)
            if hist_dirty:
                collect.save_history(hist)
        save_usage(usage, now)
    print_summary(snap, usage, dry)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    sys.exit(main())
