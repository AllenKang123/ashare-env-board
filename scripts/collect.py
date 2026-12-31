#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A股环境看板 · 数据采集（路线 B：静态前端 + 固定路径 latest.json）

流程：
  1. 腾讯行情（指数快照）→ 指数、两市成交额
  2. 东财 push2ex（涨停/炸板/跌停池）→ 涨停梯队、连板高度、封板率
  3. 东财 clist（全市场快照，主）或腾讯排行（备用）→ 涨跌家数、分布、行业中位数
  4. 东财 datacenter-web → 两融余额（T+1）
  5. 东财 kline（可用时）→ 回填成交额历史；否则用本地滚动历史 → 20 日均额
输出：
  web/data/latest.json           每次覆盖写入（前端固定路径读取）
  web/data/daily/YYYY-MM-DD.json 收盘定稿归档
  web/data/history/turnover.json 两市成交额滚动历史（用于较上日、20 日均额）

仅依赖 Python 标准库。用法：python scripts/collect.py
"""

import json
import re
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "web" / "data"
DAILY_DIR = DATA_DIR / "daily"
HISTORY_FILE = DATA_DIR / "history" / "turnover.json"
TZ = timezone(timedelta(hours=8))

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

INDICES = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
    ("sh000300", "沪深300"),
]

CLIST_URL = (
    "https://push2.eastmoney.com/api/qt/clist/get?pn={pn}&pz=100&po=1&np=1&fltt=2&invt=2"
    "&fid=f3&fs=m:0+t:6,m:0+t:80,m:1+t:2,m:1+t:23,m:0+t:81+s:2048"
    "&fields=f3,f6,f12,f14,f100"
)
TENCENT_RANK_URL = (
    "https://proxy.finance.qq.com/cgi/cgi-bin/rank/hs/getBoardRankList"
    "?board_code=aStock&sort_type=price&direct=down&offset={off}&count=100"
)


def http_get(url, headers=None, timeout=20, retries=3, encoding="utf-8"):
    last = None
    for i in range(retries):
        try:
            req = Request(url, headers={"User-Agent": UA, "Accept": "*/*", **(headers or {})})
            with urlopen(req, timeout=timeout) as resp:
                return resp.read().decode(encoding, "replace")
        except Exception as exc:  # noqa: BLE001 - 采集脚本需对任意网络异常重试
            last = exc
            time.sleep(0.8 * (i + 1))
    raise RuntimeError(f"请求失败 {url[:80]} -> {last}")


def num(value):
    return value if isinstance(value, (int, float)) else None


def safe_float(value, default=0.0):
    """把接口返回的数值字段（可能是 '-'、空串、None）安全转为 float。"""
    if value is None or value == "" or value == "-":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def brief(exc):
    """把底层网络异常转成适合展示在页面上的短提示。"""
    low = str(exc).lower()
    if any(k in low for k in ("closed connection", "reset", "timed out", "timeout", "refused")):
        return "连接被重置或超时"
    if "429" in low or "403" in low:
        return "被限流"
    return type(exc).__name__


def round2(value):
    return None if value is None else round(value, 2)


# ---------- 指数快照（腾讯） ----------

def fetch_tencent_quotes(codes):
    raw = http_get("https://qt.gtimg.cn/q=" + ",".join(codes), encoding="gbk")
    out = {}
    for line in raw.strip().split(";"):
        m = re.match(r'v_(\w+)="(.*)"', line.strip())
        if not m:
            continue
        f = m.group(2).split("~")
        if len(f) < 38:
            continue
        out[m.group(1)] = {
            "name": f[1],
            "price": safe_float(f[3]),
            "pct": safe_float(f[32]),
            "ts": str(f[30] or ""),
            "amount_yi": round(safe_float(f[37]) / 1e4, 1),
        }
    return out


# ---------- 全市场快照：东财 clist（主）/ 腾讯排行（备用） ----------

def fetch_em_clist():
    first = json.loads(http_get(CLIST_URL.format(pn=1)))
    data = first.get("data") or {}
    total = data.get("total") or 0
    items = list(data.get("diff") or [])
    pages = (total + 99) // 100
    if pages > 1:
        def page(pn):
            time.sleep(0.12)
            payload = json.loads(http_get(CLIST_URL.format(pn=pn), retries=2))
            return (payload.get("data") or {}).get("diff") or []

        with ThreadPoolExecutor(max_workers=3) as pool:
            for chunk in pool.map(page, range(2, pages + 1)):
                items.extend(chunk)

    stocks = []
    for row in items:
        code = str(row.get("f12") or "")
        pct = num(row.get("f3"))
        if not code or pct is None:
            continue
        if code.startswith(("4", "8", "92")):  # 北交所
            continue
        stocks.append({
            "code": code,
            "name": str(row.get("f14") or ""),
            "pct": pct,
            "amount": num(row.get("f6")) or 0.0,
            "sector": str(row.get("f100") or "未分类"),
        })
    if len(stocks) < 1000:
        raise RuntimeError(f"全市场快照数量异常：{len(stocks)}")
    return {"stocks": stocks, "source": "东财全市场快照", "partial": False}


def fetch_tencent_rank():
    first = json.loads(http_get(TENCENT_RANK_URL.format(off=0)))
    total = (first.get("data") or {}).get("total") or 0
    rows = list((first.get("data") or {}).get("rank_list") or [])
    offsets = list(range(100, total, 100))
    if offsets:
        def page(off):
            time.sleep(0.1)
            payload = json.loads(http_get(TENCENT_RANK_URL.format(off=off), retries=2))
            return (payload.get("data") or {}).get("rank_list") or []

        with ThreadPoolExecutor(max_workers=3) as pool:
            for chunk in pool.map(page, offsets):
                rows.extend(chunk)

    stocks = []
    for r in rows:
        pct = safe_float(r.get("zdf"), None)
        if pct is None:
            continue
        code = str(r.get("code") or "")
        stocks.append({
            "code": code[2:] if len(code) > 2 else code,
            "name": str(r.get("name") or ""),
            "pct": pct,
            "amount": safe_float(r.get("turnover")) * 1e4,
            "sector": "未分类",
        })
    if len(stocks) < 1000:
        raise RuntimeError(f"腾讯排行数量异常：{len(stocks)}")
    return {"stocks": stocks, "source": "腾讯排行（沪深主板+创业板）", "partial": True}


def build_breadth(stocks, partial, source):
    up = sum(1 for s in stocks if s["pct"] > 0)
    down = sum(1 for s in stocks if s["pct"] < 0)
    flat = sum(1 for s in stocks if s["pct"] == 0)
    total = len(stocks)
    five = [
        sum(1 for s in stocks if s["pct"] > 5),
        sum(1 for s in stocks if 0 < s["pct"] <= 5),
        flat,
        sum(1 for s in stocks if -5 <= s["pct"] < 0),
        sum(1 for s in stocks if s["pct"] < -5),
    ]
    return {
        "up": up,
        "down": down,
        "flat": flat,
        "total": total,
        "up_ratio": round2(up / total * 100) if total else None,
        "median_pct": round2(statistics.median(s["pct"] for s in stocks)) if total else None,
        "five": five,
        "partial": partial,
        "source": source,
    }


def build_sectors(stocks, partial, top=10):
    if partial:  # 备用源没有行业字段，不臆造
        return []
    groups = {}
    for s in stocks:
        g = groups.setdefault(s["sector"], {"amount": 0.0, "count": 0, "up": 0})
        g["amount"] += s["amount"]
        g["count"] += 1
        if s["pct"] > 0:
            g["up"] += 1
    total = sum(g["amount"] for g in groups.values()) or 1.0
    rows = [
        {
            "name": name,
            "amount_yi": round(g["amount"] / 1e8, 1),
            "share": round(g["amount"] / total * 100, 2),
            "up_ratio": round(g["up"] / g["count"] * 100, 1),
            "count": g["count"],
        }
        for name, g in groups.items()
    ]
    rows.sort(key=lambda x: x["amount_yi"], reverse=True)
    return rows[:top]


# ---------- 涨停 / 炸板 / 跌停池（东财 push2ex） ----------

def hhmmss(value):
    if not isinstance(value, int):
        return "—"
    return f"{value // 10000:02d}:{value // 100 % 100:02d}:{value % 100:02d}"


def fetch_pool(kind, date_compact):
    sort = "fund%3Aasc" if kind == "DT" else "fbt%3Aasc"
    url = (f"https://push2ex.eastmoney.com/getTopic{kind}Pool?ut=7eea3edcaed734bea9cbfc24409ed989"
           f"&dpt=wz.ztzt&Pageindex=0&pagesize=300&sort={sort}&date={date_compact}")
    payload = json.loads(http_get(url, headers={"Referer": "https://quote.eastmoney.com/"})) or {}
    return (payload.get("data") or {}).get("pool") or []


def parse_zt(pool):
    rows = []
    for x in pool:
        rows.append({
            "code": str(x.get("c")),
            "name": str(x.get("n") or ""),
            "pct": round2(x.get("zdp")),
            "boards": int(x.get("lbc") or 1),
            "first_seal": hhmmss(x.get("fbt")),
            "last_seal": hhmmss(x.get("lbt")),
            "open_times": int(x.get("zbc") or 0),
            "sealed_yi": round((x.get("fund") or 0) / 1e8, 2),
            "float_yi": round((x.get("ltsz") or 0) / 1e8, 2),
            "turnover": round2(x.get("hs")),
            "amount_yi": round((x.get("amount") or 0) / 1e8, 2),
            "sector": str(x.get("hybk") or "—"),
        })
    rows.sort(key=lambda r: (-r["boards"], r["first_seal"]))
    return rows


# ---------- 两融余额（东财 datacenter） ----------

def fetch_margin():
    url = ("https://datacenter-web.eastmoney.com/api/data/v1/get?reportName=RPTA_RZRQ_LSHJ"
           "&columns=ALL&source=WEB&client=WEB&sortColumns=dim_date&sortTypes=-1"
           "&pageSize=10&pageNumber=1")
    payload = json.loads(http_get(url))
    rows = ((payload.get("result") or {}).get("data")) or []
    for r in rows:
        if r.get("RZRQYE") is not None:
            return {
                "date": str(r.get("DIM_DATE") or "")[:10],
                "balance_yi": round(r["RZRQYE"] / 1e8, 2),
                "financing_yi": round((r.get("RZYE") or 0) / 1e8, 2),
                "short_yi": round((r.get("RQYE") or 0) / 1e8, 2),
                "net_buy_yi": round((r.get("RZJME") or 0) / 1e8, 2),
            }
    return None


# ---------- 成交额历史（本地滚动 + 东财 kline 回填） ----------

def fetch_kline_amount(secid, lmt=40):
    url = (f"https://push2his.eastmoney.com/api/qt/stock/kline/get?secid={secid}"
           f"&fields1=f1,f2,f3&fields2=f51,f52,f53,f54,f55,f56,f57&klt=101&fqt=1&end=20500101&lmt={lmt}")
    payload = json.loads(http_get(url, retries=2))
    rows = []
    for line in ((payload.get("data") or {}).get("klines") or []):
        p = line.split(",")
        rows.append({"date": p[0], "close": float(p[2]), "amount": float(p[6])})
    return rows


def load_history():
    try:
        payload = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        return {str(k): float(v) for k, v in (payload.get("days") or {}).items()}
    except Exception:  # noqa: BLE001 - 首次运行没有历史文件
        return {}


def save_history(days):
    payload = {"format": 1, "unit": "亿元", "days": dict(sorted(days.items()))}
    write_json(HISTORY_FILE, payload)


def build_turnover(hist, as_of, turnover_total):
    """由本地历史 + 当日成交额计算较上日与 20 日均额（两套采集脚本共用，保证口径一致）。"""
    prior_days = sorted(d for d in hist if d < as_of)
    prev_total = hist[prior_days[-1]] if prior_days else None
    ma20_base = prior_days[-20:]
    ma20 = (sum(hist[d] for d in ma20_base) / len(ma20_base)) if len(ma20_base) == 20 else None
    return {
        "date": as_of,
        "total_yi": turnover_total,
        "prev_yi": round(prev_total, 1) if prev_total else None,
        "chg_pct": round((turnover_total / prev_total - 1) * 100, 1) if prev_total else None,
        "ma20_yi": round(ma20, 1) if ma20 else None,
        "ratio_ma20": round(turnover_total / ma20 * 100, 1) if ma20 else None,
    }


def build_flags(turnover, limitup, prev_limitup):
    """固定风险规则（两套采集脚本共用，保证阈值与文案一致）。"""
    flags = []
    if turnover["ratio_ma20"] is not None:
        flags.append({
            "name": "量能收缩",
            "hit": turnover["ratio_ma20"] < 80,
            "basis": f"两市成交额为 20 日均额的 {turnover['ratio_ma20']:.1f}%",
        })
    if prev_limitup:
        flags.append({
            "name": "昨涨停承压",
            "hit": prev_limitup["big_loss_ratio"] >= 30,
            "basis": (f"昨涨停 {prev_limitup['sample']} 家，今日跌超 5% {prev_limitup['big_loss']} 家，"
                      f"占 {prev_limitup['big_loss_ratio']:.1f}%"),
        })
    flags.append({
        "name": "跌停多于涨停",
        "hit": limitup["limitdown"] > limitup["count"],
        "basis": f"涨停 {limitup['count']} 家 / 跌停 {limitup['limitdown']} 家",
    })
    return flags


def market_state(now, as_of):
    """根据当前时间与行情日判断市场阶段（两套采集脚本共用）。"""
    today = now.strftime("%Y-%m-%d")
    hm = now.hour * 100 + now.minute
    if as_of == today:
        if hm < 915:
            return "preopen", "盘前 · 显示上一交易日"
        if hm <= 1500:
            return "intraday", "盘中 · 定时更新"
        return "closed", "已收盘 · 定稿"
    if now.weekday() < 5 and hm < 930:  # 含 09:15–09:30 集合竞价时段，均属盘前
        return "preopen", "盘前 · 显示上一交易日"
    return "holiday", "休市 · 显示最近收盘"


# ---------- 主流程 ----------

def build_snapshot(now):
    warnings = []

    def attempt(name, fn, default=None, critical=False):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            if critical:
                raise
            warnings.append(f"{name}暂不可用（{brief(exc)}）")
            return default

    quotes = attempt("指数快照", lambda: fetch_tencent_quotes([c for c, _ in INDICES]), default={})
    if "sh000001" not in quotes or "sz399001" not in quotes:
        raise RuntimeError("缺少上证或深证指数快照，无法确定交易日")

    ts = str(quotes["sh000001"]["ts"])  # 20261225161427
    if not re.fullmatch(r"\d{14}", ts):
        raise RuntimeError(f"指数快照时间戳异常：{ts!r}")
    as_of = f"{ts[0:4]}-{ts[4:6]}-{ts[6:8]}"
    as_of_time = f"{as_of} {ts[8:10]}:{ts[10:12]}"

    indices = [
        {
            "name": name,
            "code": tcode[2:],
            "close": round2((quotes.get(tcode) or {}).get("price")),
            "pct": round2((quotes.get(tcode) or {}).get("pct")),
            "amount_yi": (quotes.get(tcode) or {}).get("amount_yi"),
        }
        for tcode, name in INDICES
    ]

    # 两市成交额（上证 + 深证成指成交额，单位亿元）
    turnover_total = round(quotes["sh000001"]["amount_yi"] + quotes["sz399001"]["amount_yi"], 1)

    # 成交额历史：先尝试东财 kline 回填（失败不阻塞），再叠加当日
    hist = load_history()
    hist_dirty = False
    try:
        klines = {}
        for secid in ("1.000001", "0.399001"):
            for r in fetch_kline_amount(secid, 40):
                klines[r["date"]] = klines.get(r["date"], 0.0) + r["amount"] / 1e8
        for day, amount in klines.items():
            hist[day] = round(amount, 1)
            hist_dirty = True
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"成交额历史回填失败（使用本地历史，{brief(exc)}）")
    if hist.get(as_of) != turnover_total:
        hist[as_of] = turnover_total
        hist_dirty = True

    turnover = build_turnover(hist, as_of, turnover_total)

    # 全市场快照：东财 clist 主，腾讯排行备用
    market = attempt("东财全市场快照", fetch_em_clist, default=None)
    if market is None:
        market = attempt("腾讯排行", fetch_tencent_rank, default=None)
        if market is not None:
            warnings.append("东财全市场快照不可用，已降级为腾讯排行：不含科创板/北交所，行业数据暂缺")
    stocks = market["stocks"] if market else []
    partial = market["partial"] if market else False
    source = market["source"] if market else "不可用"
    breadth = build_breadth(stocks, partial, source) if stocks else None
    sectors = build_sectors(stocks, partial) if stocks else []

    # 涨跌停池
    compact = as_of.replace("-", "")
    zt_pool = attempt("涨停池", lambda: fetch_pool("ZT", compact), default=[])
    zb_pool = attempt("炸板池", lambda: fetch_pool("ZB", compact), default=[])
    dt_pool = attempt("跌停池", lambda: fetch_pool("DT", compact), default=[])
    if not zt_pool and not zb_pool and not dt_pool:
        warnings.append("涨跌停池返回为空（可能接口限流或非交易日）")
    zt_rows = parse_zt(zt_pool)
    zt_codes = {r["code"] for r in zt_rows}
    limits, broken, limitdown = len(zt_rows), len(zb_pool), len(dt_pool)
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
    }

    # 上一交易日（用腾讯日线取交易日序列，仅取日期）
    prev_date = None
    try:
        raw = http_get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000001,day,,,5,qfq")
        days = [row[0] for row in (((json.loads(raw).get("data") or {}).get("sh000001") or {}).get("day") or [])]
        days = [d for d in days if d < as_of]
        prev_date = days[-1] if days else None
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"上一交易日暂不可用（{brief(exc)}）")

    prev_limitup = None
    if prev_date and stocks:
        prev_pool = attempt("昨日涨停池", lambda: fetch_pool("ZT", prev_date.replace("-", "")), default=None)
        if prev_pool:
            pct_map = {s["code"]: s["pct"] for s in stocks}
            prev_codes = [str(x.get("c")) for x in prev_pool]
            vals = [pct_map[c] for c in prev_codes if c in pct_map]
            if vals:
                big_loss = sum(1 for v in vals if v <= -5)
                promoted = sum(1 for c in prev_codes if c in zt_codes)
                prev_limitup = {
                    "date": prev_date,
                    "sample": len(vals),
                    "avg_pct": round(sum(vals) / len(vals), 2),
                    "up_ratio": round(sum(1 for v in vals if v > 0) / len(vals) * 100, 1),
                    "big_loss": big_loss,
                    "big_loss_ratio": round(big_loss / len(vals) * 100, 1),
                    "promoted": promoted,
                    "promotion_rate": round(promoted / len(vals) * 100, 1),
                }

    margin = attempt("两融余额", fetch_margin, default=None)

    # 风险提示（固定规则，依据写在 basis）
    flags = build_flags(turnover, limitup, prev_limitup)

    # 市场状态
    state, label = market_state(now, as_of)

    snapshot = {
        "format": 1,
        "data_source": "free",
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
    return snapshot, hist, hist_dirty


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def main(fallback_reason=None):
    now = datetime.now(TZ)
    snap, hist, hist_dirty = build_snapshot(now)
    if fallback_reason:
        snap["fallback_reason"] = str(fallback_reason)
        snap["warnings"] = list(snap.get("warnings") or []) + [f"iFinD 不可用，已回退免费数据源：{fallback_reason}"]
    write_json(DATA_DIR / "latest.json", snap)
    if snap["is_final"]:
        write_json(DAILY_DIR / f"{snap['as_of']}.json", snap)
        if hist_dirty:
            save_history(hist)

    br, lu, to = snap["breadth"], snap["limitup"], snap["turnover"]
    print(f"[{snap['fetched_at']}] 行情日 {snap['as_of']} · {snap['market_state_label']}")
    if br:
        print(f"  涨跌 {br['up']}/{br['down']} 平 {br['flat']} 中位 {br['median_pct']}% ({br['source']})")
    print(f"  涨停 {lu['count']} 炸板 {lu['broken']} 跌停 {lu['limitdown']} 封板率 {lu['seal_rate']}% 最高 {lu['max_board']} 板")
    print(f"  成交 {to['total_yi']} 亿 较上日 {to['chg_pct']}% 20日均 {to['ratio_ma20']}%")
    if snap["warnings"]:
        print("  警告:")
        for w in snap["warnings"]:
            print("   -", w)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    sys.exit(main())
