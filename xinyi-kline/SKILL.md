---
name: xinyi-kline
description: Convert local 心忆复盘 (Xinyi Review) .min binary K-line files into any-period OHLCV (1m/5m/15m/30m/60m/daily) and build main-contract continuous data. Use when the user has local Xinyi data under E:\application\心忆交易导师(期货版)\Data and its per-symbol subfolders, wants arbitrary-period K-lines from Xinyi files, needs main-contract filtering by volume/open interest, or needs to cross-validate converted K-lines against Tianqin/TqSdk continuous bars.
---

# Xinyi K-line Converter

Convert local 心忆复盘 `.min` files (one file per day per symbol) into any-period
OHLCV and directly select the main contract by volume/open interest.

## Quick start

Run with Python that has `pandas` (e.g. `C:\Users\mumu\Documents\tianqing\.venv\Scripts\python.exe`).
On Windows set `$env:PYTHONUTF8='1'` first.

```powershell
$env:PYTHONUTF8='1'
python "C:\Users\mumu\.codex\skills\xinyi-kline\scripts\build_xinyi_kline.py" --symbol jm --days 30 --period 5m --out .\out
```

Outputs in `--out`:

- `{symbol}_{period}.csv`: `datetime, trade_date, contract, open, high, low, close, volume, open_oi`
- `{symbol}_main_map.csv`: per-day main contract with `cum_volume / open_oi / records`
- `{symbol}_summary.json`: file range, bar count, incomplete days, parse problems

Use `--period daily` for trading-day daily bars, `--cache-dir` to cache the parsed
1m main series so later period conversions skip parsing, and `--all-contracts` to
keep every real contract instead of the main one.

## Main-contract selection

Default is main-only. For each daily file, filter out contracts containing `9999`,
require >= 100 minute records, then pick the contract with the largest last
`cum_volume`, breaking ties by largest last `open_oi`. On JM this matched TqSdk
KQ.m mapping for 1000/1000 shared trading days.

## Rules that prevent known failures

1. Never match night-session bars with `calendar date + 21:00`; use `trade_date`
   or the calendar `bar_start` DatetimeIndex. Night bars belong to the next
   trading day.
2. Report (or drop with `--require-complete`) days whose first bar is not
   `21:00` or `09:00` and whose last bar is not `14:55`; holiday next days often
   have no night session.
3. Filter out `*9999` placeholder contracts before any aggregation.
4. Windows + Chinese paths: set `PYTHONUTF8=1`; write scripts as UTF-8 files,
   never pipe Chinese through PowerShell stdin.

## Cross-validation against Tianqin

When the converted data feeds a backtest, validate with TqSdk live continuous bars:

```powershell
python "C:\Users\mumu\.codex\skills\xinyi-kline\scripts\validate_with_tq.py" --xinyi-csv .\out\jm_5m.csv --symbol KQ.m@DCE.jm --period-sec 300 --data-length 3000 --tick 0.5
```

It aligns on calendar bar-start minute and reports tolerance-based match rates
plus a zero-diff rate and per-field diff counts. Measured on JM 30d 5m:
zero-diff bars ~56%; remaining diffs are almost entirely in `open` (mostly
exactly 1 tick, session first bars up to 10 ticks), while high/low/close are
~99%+ identical. Main-contract switch days can add mapping differences; volume
is not compared. Exit code 0 means the core match rate (excluding session
first bars, tolerance 1 tick) is >= 95%.

## Format reference

See `references/xinyi-format.md` for the binary layout (67-byte records, dynamic
section headers, 1990 epoch) and the full pitfall list.
