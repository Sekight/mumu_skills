#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_market_data.py
从新浪期货公开接口抓取真实 K 线数据，输出 Codex trend-analysis 可用的 CSV。

输出文件：<输出目录>/<品种>_<周期>.csv
CSV 列：date,open,high,low,close,volume

用法示例：
    python fetch_market_data.py --variety 焦煤 --output-dir D:/data/futures --timeframes 日线,4H,1H
"""

import argparse
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd
import urllib.parse
import urllib.request

DAILY_URL = (
    "https://stock2.finance.sina.com.cn/futures/api/json.php/"
    "InnerFuturesNewService.getDailyKLine"
)
MINUTE_URL = (
    "https://stock2.finance.sina.com.cn/futures/api/json.php/"
    "InnerFuturesNewService.getFewMinLine"
)
SNAPSHOT_URL = "https://hq.sinajs.cn/list=nf_{symbol}"

REQUEST_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Referer": "https://finance.sina.com.cn/",
}


def http_get(url: str, params: dict | None = None, timeout: int = 30, decode: bool = True) -> str | bytes:
    """使用标准库发起 GET 请求，避免额外依赖 requests。"""
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=REQUEST_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return raw.decode("utf-8", errors="replace") if decode else raw

VARIETY_SYMBOLS = {
    "沪铜": "cu", "螺纹钢": "rb", "热卷": "hc", "铁矿石": "i",
    "焦炭": "j", "焦煤": "jm", "原油": "sc", "黄金": "au",
    "白银": "ag", "沪铝": "al", "沪锌": "zn", "沪镍": "ni",
    "沪铅": "pb", "沪锡": "sn", "橡胶": "ru", "沥青": "bu",
    "燃油": "fu", "低硫燃油": "lu", "20号胶": "nr", "不锈钢": "ss",
    "豆粕": "m", "豆油": "y", "豆一": "a", "豆二": "b",
    "棕榈油": "p", "玉米": "c", "玉米淀粉": "cs", "粳米": "rr",
    "PTA": "ta", "甲醇": "ma", "聚乙烯": "l", "聚丙烯": "pp",
    "PVC": "v", "乙二醇": "eg", "苯乙烯": "eb", "短纤": "pf",
    "纯碱": "sa", "烧碱": "sh", "尿素": "ur", "玻璃": "fg",
    "白糖": "sr", "棉花": "cf", "棉纱": "cy", "菜籽油": "oi",
    "菜粕": "rm", "菜籽": "rs", "苹果": "ap", "红枣": "cj",
    "花生": "pk", "纸浆": "sp", "生猪": "lh", "鸡蛋": "jd",
    "硅铁": "sf", "锰硅": "sm", "工业硅": "si", "碳酸锂": "lc",
    "氧化铝": "ao", "集运欧线": "ec", "瓶片": "pr", "原木": "lg",
    "沪深300": "if", "中证500": "ic", "中证1000": "im", "上证50": "ih",
    "国债期货": "t",
}

TIMEFRAME_TYPES = {
    "1min": 1,
    "5min": 5,
    "15min": 15,
    "30min": 30,
    "1H": 60,
    "4H": 240,
}


def normalize_symbol(raw: str) -> str:
    """把用户输入规范为交易所代码小写（不带 0 后缀）。"""
    s = str(raw).strip().lower()
    if s.endswith("0") and len(s) > 1 and s[-2].isalpha():
        s = s[:-1]
    return s


def parse_sina_json(text: str):
    """新浪接口返回 JS 风格 JSON，截取首尾方括号后解析。"""
    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1 or end <= start:
        raise RuntimeError("接口返回不是 JSON 数组，样本：" + text[:300])
    return json.loads(text[start:end + 1])


def records_to_df(records: list, is_intraday: bool = False) -> pd.DataFrame:
    rows = []
    for r in records:
        if not isinstance(r, dict):
            raise RuntimeError("接口元素不是 dict，样本：" + str(r)[:300])
        if is_intraday:
            d = str(r.get("d", "")).strip()
            t = str(r.get("t", "")).strip()
            dt = f"{d} {t}" if (d and t) else (d if " " in d else d)
        else:
            dt = str(r.get("d") or r.get("date") or r.get("day", "")).strip()
        rows.append({
            "date": dt,
            "open": _to_float(r, ("o", "open")),
            "high": _to_float(r, ("h", "high")),
            "low": _to_float(r, ("l", "low")),
            "close": _to_float(r, ("c", "close")),
            "volume": _to_float(r, ("v", "volume")),
        })
    df = pd.DataFrame(rows)
    if df.empty:
        raise RuntimeError("接口返回空数据")
    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    if not is_intraday:
        df["date"] = df["date"].dt.strftime("%Y-%m-%d")
    else:
        df["date"] = df["date"].dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


def _to_float(r: dict, keys: tuple) -> float:
    for k in keys:
        v = r.get(k)
        if v is not None and str(v).strip() not in ("", "0"):
            try:
                return float(v)
            except (TypeError, ValueError):
                continue
    return 0.0


def fetch_daily(code: str) -> pd.DataFrame:
    text = http_get(DAILY_URL, params={"symbol": f"{code}0"})
    return records_to_df(parse_sina_json(text), is_intraday=False)


def fetch_minute(code: str, mtype: int) -> pd.DataFrame:
    text = http_get(MINUTE_URL, params={"symbol": f"{code}0", "type": mtype})
    return records_to_df(parse_sina_json(text), is_intraday=True)


def fetch_snapshot(code: str) -> list:
    raw = http_get(SNAPSHOT_URL.format(symbol=f"{code.upper()}0"), timeout=15, decode=False)
    text = raw.decode("gbk", errors="replace")
    if '"' not in text:
        return []
    return text.split('"', 2)[1].split(",")


def aggregate_today_bar(minute_df: pd.DataFrame, today: date) -> dict | None:
    """按期货交易日聚合当日日 K：前一日 21:00 夜盘 + 当日日盘。"""
    if minute_df.empty:
        return None
    df = minute_df.copy()
    df["date"] = pd.to_datetime(df["date"])
    prev = today - timedelta(days=1)
    night = (df["date"].dt.date == prev) & (df["date"].dt.time >= time(21, 0))
    day = (df["date"].dt.date == today) & (df["date"].dt.time <= time(15, 30))
    sub = df[night | day]
    if sub.empty:
        return None
    return {
        "date": today.strftime("%Y-%m-%d"),
        "open": float(sub["open"].iloc[0]),
        "high": float(sub["high"].max()),
        "low": float(sub["low"].min()),
        "close": float(sub["close"].iloc[-1]),
        "volume": float(sub["volume"].sum()),
    }


def save_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8-sig")


def main() -> int:
    parser = argparse.ArgumentParser(description="抓取新浪期货真实 K 线数据")
    parser.add_argument("--variety", required=True, help="品种中文名，如 焦煤、沪铜")
    parser.add_argument("--symbol", help="可选，直接指定交易所代码，如 jm 或 jm0")
    parser.add_argument("--output-dir", default=".", help="CSV 输出目录")
    parser.add_argument("--timeframes", default="日线,4H,1H",
                        help="逗号分隔周期，支持 日线/1min/5min/15min/30min/1H/4H")
    parser.add_argument("--count", type=int, default=180, help="日线历史条数")
    args = parser.parse_args()

    variety = args.variety.strip()
    code = normalize_symbol(args.symbol) if args.symbol else VARIETY_SYMBOLS.get(variety)
    if not code:
        print(f"错误：未识别品种 {variety}，可用 --symbol 指定代码")
        return 1

    output_dir = Path(args.output_dir)
    timeframes = [t.strip() for t in args.timeframes.split(",") if t.strip()]
    if not timeframes:
        print("错误：--timeframes 为空")
        return 1

    today = datetime.now().date()
    daily_df = None
    minute_cache = {}
    files = []

    try:
        if "日线" in timeframes:
            daily_df = fetch_daily(code)
            if len(daily_df) > args.count:
                daily_df = daily_df.tail(args.count).reset_index(drop=True)

            last_date = pd.to_datetime(daily_df["date"].iloc[-1]).date()
            fresh = last_date >= today
            snapshot_fields = fetch_snapshot(code)

            if not fresh and "1min" not in timeframes:
                try:
                    minute_cache["1min"] = fetch_minute(code, 1)
                except Exception as exc:
                    print(f"警告：1 分钟线获取失败，跳过当日聚合：{exc}")
            if not fresh and minute_cache.get("1min") is not None:
                bar = aggregate_today_bar(minute_cache["1min"], today)
                if bar is not None:
                    daily_df = pd.concat(
                        [daily_df, pd.DataFrame([bar])], ignore_index=True
                    )
                    daily_df = daily_df.sort_values("date").reset_index(drop=True)
                    print(f"已用 1 分钟线聚合当日日 K：{bar['date']}")
                else:
                    print("提示：暂无当日分钟数据（可能未开盘或周末），保持日线最新日期不变")

            last_close = float(daily_df["close"].iloc[-1])
            print(f"日线最新日期：{pd.to_datetime(daily_df['date'].iloc[-1]).date()}")
            if snapshot_fields and len(snapshot_fields) > 7:
                try:
                    snap_close = float(snapshot_fields[7])
                    diff = abs(last_close - snap_close) / snap_close * 100
                    print(f"快照交叉校验：最新收盘 {last_close} vs 快照最新 {snap_close}，差异 {diff:.3f}%")
                except (TypeError, ValueError):
                    print("快照交叉校验：最新价字段不可解析")
            else:
                print("快照交叉校验：快照为空或字段不足")

            daily_path = output_dir / f"{variety}_日线.csv"
            save_csv(daily_df, daily_path)
            files.append(str(daily_path))

        for tf in timeframes:
            if tf == "日线":
                continue
            mtype = TIMEFRAME_TYPES.get(tf)
            if mtype is None:
                print(f"错误：不支持的周期 {tf}")
                return 1
            minute_df = minute_cache.get(tf)
            if minute_df is None:
                minute_df = fetch_minute(code, mtype)
                minute_cache[tf] = minute_df
            path = output_dir / f"{variety}_{tf}.csv"
            save_csv(minute_df, path)
            files.append(str(path))
            print(f"{tf} 最新时间：{minute_df['date'].iloc[-1]}，共 {len(minute_df)} 条")

    except Exception as exc:
        print(f"错误：抓取失败 - {exc}")
        return 1

    print(f"完成，共生成 {len(files)} 个文件：")
    for f in files:
        print(f"  {f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
