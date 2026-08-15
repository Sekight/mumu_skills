# -*- coding: utf-8 -*-
"""Build arbitrary-period OHLCV from Xinyi local .min files.

Self-contained: no project-specific paths. Data root defaults to the Xinyi
software data folder and can be overridden with --data-root.

Examples:
  python build_xinyi_kline.py --symbol jm --days 30 --period 5m --out ./out
  python build_xinyi_kline.py --symbol jm --days 1000 --period daily --out ./out
  python build_xinyi_kline.py --symbol rb --days 200 --period 15m --out ./out --cache-dir ./cache
  python build_xinyi_kline.py --symbol jm --days 30 --period 5m --out ./out --all-contracts
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

from parse_xinyi import parse_file, add_datetime_cols

DEFAULT_DATA_ROOT = r"E:\application\心忆交易导师(期货版)\Data"
MIN_CONTRACT_RECORDS = 100
MIN_DAY_RECORDS = 200


def parse_period(period: str) -> int | None:
    """Return minutes for intraday periods, None for daily."""
    p = period.strip().lower()
    if p in ("daily", "day", "d", "1d"):
        return None
    if p.endswith("min"):
        p = p[:-3]
    elif p.endswith("m"):
        p = p[:-1]
    minutes = int(p)
    if minutes <= 0:
        raise ValueError(f"bad period: {period!r}")
    return minutes


def collect_files(data_root: Path, symbol: str, days: int,
                  end_date: str | None) -> list[Path]:
    symbol_dir = data_root / symbol
    if not symbol_dir.is_dir():
        raise SystemExit(f"symbol dir not found: {symbol_dir}")
    files = sorted(symbol_dir.glob(f"{symbol}_*.min"))
    if not files:
        raise SystemExit(f"no .min files in {symbol_dir}")
    if end_date:
        end = pd.Timestamp(end_date).date()
        files = [f for f in files if file_date(f.name, symbol) <= end]
    if len(files) < days:
        print(f"warning: requested {days} days, only {len(files)} files available",
              file=sys.stderr)
    return files[-days:]


def file_date(name: str, symbol: str) -> object:
    try:
        return pd.Timestamp(name.split("_")[1][:8]).date()
    except Exception:
        return pd.Timestamp.min.date()


def parse_main_days(files: list[Path]) -> tuple[pd.DataFrame, list[dict], list[dict]]:
    """Parse files and select the main contract per day by cum_volume + open_oi."""
    frames: list[pd.DataFrame] = []
    main_rows: list[dict] = []
    problems: list[dict] = []
    for f in files:
        try:
            xy = parse_file(f)
        except Exception as e:
            problems.append({"file": f.name, "stage": "parse", "detail": str(e)[:150]})
            continue
        xy = add_datetime_cols(xy)
        xy = xy[~xy["contract"].str.contains("9999", na=False)]
        g = xy.groupby("contract").agg(
            records=("bar_start", "count"),
            last_cum_vol=("cum_volume", "last"),
            last_oi=("open_oi", "last"),
        )
        g = g[g["records"] >= MIN_CONTRACT_RECORDS]
        if g.empty:
            problems.append({"file": f.name, "stage": "no-contract", "detail": ""})
            continue
        g = g.sort_values(["last_cum_vol", "last_oi"], ascending=False)
        main = str(g.index[0])
        one = xy[xy["contract"] == main].sort_values("bar_start").copy()
        if len(one) < MIN_DAY_RECORDS:
            problems.append({"file": f.name, "stage": "few-records",
                             "detail": f"{main} {len(one)}"})
            continue
        frames.append(one[["contract", "trade_date", "bar_start", "open", "high",
                           "low", "close", "volume", "open_oi"]])
        main_rows.append({
            "date": str(one["trade_date"].iloc[0]),
            "contract": main,
            "cum_volume": float(g.loc[main, "last_cum_vol"]),
            "open_oi": float(g.loc[main, "last_oi"]),
            "records": int(len(one)),
        })
    if not frames:
        raise SystemExit("no parseable days; check problems")
    m1 = pd.concat(frames, ignore_index=True).sort_values("bar_start").reset_index(drop=True)
    return m1, main_rows, problems


def parse_all_days(files: list[Path]) -> tuple[pd.DataFrame, list[dict]]:
    """Parse files and keep every real contract (excludes *9999)."""
    frames: list[pd.DataFrame] = []
    problems: list[dict] = []
    for f in files:
        try:
            xy = parse_file(f)
        except Exception as e:
            problems.append({"file": f.name, "stage": "parse", "detail": str(e)[:150]})
            continue
        xy = add_datetime_cols(xy)
        xy = xy[~xy["contract"].str.contains("9999", na=False)]
        g = xy.groupby("contract").agg(records=("bar_start", "count"))
        g = g[g["records"] >= MIN_CONTRACT_RECORDS]
        if g.empty:
            problems.append({"file": f.name, "stage": "no-contract", "detail": ""})
            continue
        keep = g.index
        frames.append(xy[xy["contract"].isin(keep)]
                      [["contract", "trade_date", "bar_start", "open", "high",
                        "low", "close", "volume", "open_oi"]])
    if not frames:
        raise SystemExit("no parseable days; check problems")
    m1 = pd.concat(frames, ignore_index=True).sort_values("bar_start").reset_index(drop=True)
    return m1, problems


def expected_last_time(minutes: int | None) -> str:
    """Expected last period-bar start: 14:55 for 5m, 14:59 for 1m, etc."""
    if minutes is None:
        return "14:59"  # daily completeness is judged on the raw 1m series
    total = 15 * 60 - minutes
    return f"{total // 60:02d}:{total % 60:02d}"


def incomplete_period(out: pd.DataFrame, m1: pd.DataFrame,
                     minutes: int | None) -> list[dict]:
    """Report incomplete (contract, trade_date) groups.

    Intraday: check period bars (first at 21:00/09:00, last at expected
    session end). Daily: check the raw 1m series (last minute bar 14:59).
    """
    if minutes is None:
        exp = "14:59"
        src = m1
        time_col = "bar_start"
    else:
        exp = expected_last_time(minutes)
        src = out
        time_col = "datetime"
    df = src.copy()
    df["_t"] = pd.to_datetime(df[time_col]).dt.strftime("%H:%M")
    keys = ["contract", "trade_date"] if "contract" in df.columns else ["trade_date"]
    res: list[dict] = []
    for key, grp in df.sort_values(time_col).groupby(keys):
        times = grp["_t"]
        first, last = times.iloc[0], times.iloc[-1]
        if first not in ("21:00", "09:00") or last != exp:
            row = dict(zip(keys, key if isinstance(key, tuple) else (key,)))
            row.update({"first_bar": first, "last_bar": last,
                        "expected_last": exp})
            res.append(row)
    return res


def resample(m1: pd.DataFrame, minutes: int | None) -> pd.DataFrame:
    """Aggregate 1m bars to period bars.

    Intraday: resample on calendar bar_start (night session crosses midnight,
    which is safe with a DatetimeIndex). Daily: group by trade_date.
    """
    if minutes is None:
        out = (m1.sort_values("bar_start")
                 .groupby("trade_date")
                 .agg(datetime=("bar_start", "first"),
                      open=("open", "first"), high=("high", "max"),
                      low=("low", "min"), close=("close", "last"),
                      volume=("volume", "sum"), open_oi=("open_oi", "last"))
                 .reset_index())
        out["datetime"] = out["datetime"].dt.strftime("%Y-%m-%d %H:%M:%S")
        out["trade_date"] = out["trade_date"].astype(str)
        cols = ["datetime", "trade_date", "open", "high", "low", "close",
                "volume", "open_oi"]
        return out[cols]

    freq = f"{minutes}min"
    d = m1.set_index("bar_start").sort_index()
    out = d.resample(freq, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last",
         "volume": "sum", "open_oi": "last", "trade_date": "last"})
    out = out.dropna(subset=["open"]).reset_index().rename(columns={"bar_start": "datetime"})
    out["datetime"] = out["datetime"].dt.strftime("%Y-%m-%d %H:%M:%S")
    out["trade_date"] = out["trade_date"].astype(str)
    cols = ["datetime", "trade_date", "open", "high", "low", "close", "volume",
            "open_oi"]
    return out[cols]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--symbol", required=True, help="symbol dir name, e.g. jm")
    ap.add_argument("--days", type=int, default=30,
                    help="number of most recent trading days (default 30)")
    ap.add_argument("--period", default="5m",
                    help="1m/3m/5m/15m/30m/60m or daily")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--data-root", default=DEFAULT_DATA_ROOT,
                    help=f"Xinyi data root (default {DEFAULT_DATA_ROOT})")
    ap.add_argument("--cache-dir", default=None,
                    help="optional cache dir for the parsed 1m main series")
    ap.add_argument("--end-date", default=None,
                    help="optional end date YYYY-MM-DD (default latest file)")
    ap.add_argument("--all-contracts", action="store_true",
                    help="keep every real contract instead of main only")
    ap.add_argument("--require-complete", action="store_true",
                    help="drop days whose first/last bar are not complete")
    args = ap.parse_args()

    minutes = parse_period(args.period)
    files = collect_files(Path(args.data_root), args.symbol, args.days, args.end_date)
    print(f"files: {len(files)}  range: {files[0].name} .. {files[-1].name}", flush=True)

    cache_dir = Path(args.cache_dir) if args.cache_dir else None
    main_only = not args.all_contracts
    cache_1m = cache_dir / f"{args.symbol}_main_1m_{args.days}.csv" if (
        cache_dir and main_only) else None
    cache_map = cache_dir / f"{args.symbol}_main_map_{args.days}.csv" if (
        cache_dir and main_only) else None

    if cache_1m is not None and cache_1m.exists() and cache_map.exists():
        print(f"using cache: {cache_1m}", flush=True)
        m1 = pd.read_csv(cache_1m)
        m1["trade_date"] = pd.to_datetime(m1["trade_date"]).dt.date
        m1["bar_start"] = pd.to_datetime(m1["bar_start"])
        main_rows = pd.read_csv(cache_map).to_dict("records")
        problems: list[dict] = []
    else:
        if main_only:
            m1, main_rows, problems = parse_main_days(files)
        else:
            m1, problems = parse_all_days(files)
            main_rows = []
        if cache_1m is not None:
            cache_dir.mkdir(parents=True, exist_ok=True)
            m1.to_csv(cache_1m, index=False, encoding="utf-8-sig")
            pd.DataFrame(main_rows).to_csv(cache_map, index=False, encoding="utf-8-sig")


    if main_only:
        out = resample(m1, minutes)
        out.insert(0, "contract", out["trade_date"].map(
            {str(r["date"]): r["contract"] for r in main_rows}))
    else:
        parts = []
        for contract, grp in m1.groupby("contract"):
            r = resample(grp, minutes)
            r.insert(0, "contract", contract)
            parts.append(r)
        out = pd.concat(parts, ignore_index=True)
        out = out.sort_values(["contract", "datetime"]).reset_index(drop=True)

    incomplete = incomplete_period(out, m1, minutes)
    if args.require_complete and incomplete:
        bad = set((str(r["trade_date"]), r.get("contract")) for r in incomplete)
        if "contract" in out.columns:
            keep = out.apply(
                lambda r: (str(r["trade_date"]), r["contract"]) not in bad,
                axis=1)
        else:
            keep = ~out["trade_date"].isin(
                [r["trade_date"] for r in incomplete])
        out = out[keep].reset_index(drop=True)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    period_name = "daily" if minutes is None else f"{minutes}m"
    out_csv = out_dir / f"{args.symbol}_{period_name}.csv"
    out.to_csv(out_csv, index=False, encoding="utf-8-sig")
    if main_rows:
        map_csv = out_dir / f"{args.symbol}_main_map.csv"
        pd.DataFrame(main_rows).to_csv(map_csv, index=False, encoding="utf-8-sig")

    summary = {
        "symbol": args.symbol,
        "files": len(files),
        "file_range": [files[0].name, files[-1].name],
        "period": period_name,
        "main_only": main_only,
        "bars": int(len(out)),
        "incomplete_days": incomplete,
        "problems": problems[:50],
        "problem_count": len(problems),
        "output": str(out_csv),
    }
    (out_dir / f"{args.symbol}_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"period bars: {len(out)}  incomplete days: {len(incomplete)}  "
          f"problems: {len(problems)}", flush=True)
    print(f"wrote: {out_csv}", flush=True)


if __name__ == "__main__":
    main()
