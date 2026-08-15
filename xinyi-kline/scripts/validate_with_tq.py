# -*- coding: utf-8 -*-
"""Cross-validate a Xinyi-converted K-line CSV against TqSdk continuous bars.

Aligned on calendar bar-start datetime floored to the minute. Volume is not
compared (TQ KQ.m continuous volume differs from single-contract volume).
Known expected differences: first bar of each session (21:00/09:00 open
definition) and main-contract switch days.

Usage:
  python validate_with_tq.py --xinyi-csv out/jm_5m.csv --symbol KQ.m@DCE.jm \
      --period-sec 300 --data-length 3000 --tick 0.5
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import pandas as pd

PRICE_COLS = ["open", "high", "low", "close"]


def load_env(env_path: str) -> None:
    p = Path(env_path)
    if not p.exists():
        raise SystemExit(f"env file not found: {p}")
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and "=" in line and not line.startswith("#"):
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def to_beijing(ns) -> pd.Series:
    return pd.to_datetime(ns, unit="ns", utc=True).dt.tz_convert("Asia/Shanghai")


def fetch_tq(symbol: str, period_sec: int, data_length: int,
             env_path: str) -> pd.DataFrame:
    load_env(env_path)
    from tqsdk import TqApi, TqAuth
    api = TqApi(auth=TqAuth(os.environ["TQ_USER"], os.environ["TQ_PASSWORD"]))
    try:
        k = api.get_kline_serial(symbol, period_sec, data_length=data_length)
        for _ in range(60):
            try:
                api.wait_update(deadline=10)
            except Exception:
                break
            if k.iloc[-1]["datetime"] != 0:
                break
        if k.iloc[-1]["datetime"] == 0:
            raise SystemExit("TqSdk kline never became ready")
        df = k.copy()
        df["datetime"] = to_beijing(df["datetime"]).dt.tz_localize(None)
        return df[["datetime", "open", "high", "low", "close"]].copy()
    finally:
        api.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--xinyi-csv", required=True)
    ap.add_argument("--symbol", default="KQ.m@DCE.jm")
    ap.add_argument("--period-sec", type=int, default=300)
    ap.add_argument("--data-length", type=int, default=3000)
    ap.add_argument("--env", default=r"C:\Users\mumu\Documents\tianqing\.env")
    ap.add_argument("--tick", type=float, default=0.5,
                    help="price tolerance in ticks for one match")
    ap.add_argument("--min-core-match-rate", type=float, default=0.95,
                    help="required match rate excluding session first bars")
    args = ap.parse_args()

    xy = pd.read_csv(args.xinyi_csv)
    xy["datetime"] = pd.to_datetime(xy["datetime"]).dt.floor("min")
    tq = fetch_tq(args.symbol, args.period_sec, args.data_length, args.env)
    tq["datetime"] = pd.to_datetime(tq["datetime"]).dt.floor("min")
    tq = tq[(tq["datetime"] >= xy["datetime"].min()) &
            (tq["datetime"] <= xy["datetime"].max())]
    tq = tq.sort_values("datetime").reset_index(drop=True)

    merged = xy.merge(tq, on="datetime", how="outer", suffixes=("_xy", "_tq"),
                      indicator=True)
    both = merged[merged["_merge"] == "both"].copy()
    only_xy = merged[merged["_merge"] == "left_only"]
    only_tq = merged[merged["_merge"] == "right_only"]

    for c in PRICE_COLS:
        both[f"d_{c}"] = (both[f"{c}_xy"] - both[f"{c}_tq"]).abs()
    both["max_diff"] = both[[f"d_{c}" for c in PRICE_COLS]].max(axis=1)
    both["is_session_first"] = both["datetime"].dt.strftime("%H:%M").isin(
        ["21:00", "09:00"])

    match_all = both["max_diff"] <= args.tick
    match_core = match_all & ~both["is_session_first"]
    non_first = ~both["is_session_first"]
    core_rate = float(match_core[non_first].mean()) if non_first.any() else 0.0
    all_rate = float(match_all.mean()) if len(both) else 0.0

    print(f"TQ bars: {len(tq)}  Xinyi bars: {len(xy)}  matched: {len(both)}")
    print(f"only in Xinyi: {len(only_xy)}  only in TQ: {len(only_tq)}")
    print(f"match rate all bars: {all_rate:.4f}  "
          f"excl session first: {core_rate:.4f}")
    print(f"tolerance: <= {args.tick} on all OHLC")
    exact = both[[f"d_{c}" for c in PRICE_COLS]].max(axis=1) <= 1e-9
    print(f"zero-diff bars: {int(exact.sum())}/{len(both)} ({exact.mean()*100:.2f}%)")
    for c in PRICE_COLS:
        n = int((both[f"d_{c}"] > 1e-9).sum())
        mx = float(both[f"d_{c}"].max())
        print(f"  {c} diff bars={n} max={mx:.2f}")

    worst = both.nlargest(10, "max_diff")
    if not worst.empty:
        print("\ntop mismatches (datetime | max_diff | diffs):")
        for _, r in worst.iterrows():
            diffs = {c: round(float(r[f"d_{c}"]), 3) for c in PRICE_COLS}
            print(f"  {r['datetime']}  {r['max_diff']:.3f}  {diffs}")

    passed = core_rate >= args.min_core_match_rate
    print(f"\nRESULT: {'PASS' if passed else 'FAIL'} "
          f"(core match rate {core_rate:.4f} >= {args.min_core_match_rate})")
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
