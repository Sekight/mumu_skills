# -*- coding: utf-8 -*-
"""Parse Xinyi .min files into 1-minute OHLCV DataFrames.

Binary layout (little-endian), verified on 心忆交易导师(期货版) data:
  file header: uint32 n_contracts
  per contract directory entry:
    uint16 name_len, contract name utf-16-le, 5x uint32 (0, 0, offset, 1, count)
  per contract section:
    dynamic header, then count x 67-byte minute records
  minute record fields (offset / type / meaning):
    0  uint16  cal_date_code   days since epoch (1990-01-01)
    2  uint32  start_ms        ms since midnight of cal_date
    6  uint16  cal_date_code2
    8  uint32  end_ms          start_ms + bar length
    12 uint16  trade_date_code days since epoch (trading day, night session belongs to next day)
    14 float32 open
    18 float32 high
    22 float32 low
    26 float32 close
    30 float32 settle
    34 float32 volume
    38 float32 cum_volume
    42 float32 oi_change
    46 float32 open_oi
    50 uint32  flag
    54 uint32  tick_time
    58 float32 unknown1
    62 float32 unknown2
    66 uint8   tail
"""
import struct
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

EPOCH = date(1990, 1, 1)
RECORD_BYTES = 67


def date_from_code(code: int) -> date:
    return EPOCH + timedelta(days=int(code))


def parse_file(path: Path):
    """Return one DataFrame with all contracts in the .min file."""
    data = path.read_bytes()
    pos = 4
    n = struct.unpack_from("<I", data, 0)[0]
    sections = []
    for _ in range(n):
        name_len = struct.unpack_from("<H", data, pos)[0]
        pos += 2
        name = data[pos:pos + name_len].decode("utf-16-le")
        pos += name_len
        f = struct.unpack_from("<IIIII", data, pos)
        pos += 20
        sections.append((name, f))

    frames = []
    for i, (name, f) in enumerate(sections):
        offset, count = f[2], f[4]
        next_off = sections[i + 1][1][2] if i + 1 < len(sections) else len(data)
        header_len = max(next_off - offset - count * RECORD_BYTES, 0)
        base = offset + header_len
        rows = []
        for r in range(count):
            rec = data[base + r * RECORD_BYTES: base + (r + 1) * RECORD_BYTES]
            if len(rec) < RECORD_BYTES:
                continue
            cal_code = struct.unpack_from("<H", rec, 0)[0]
            start_ms = struct.unpack_from("<I", rec, 2)[0]
            cal_code2 = struct.unpack_from("<H", rec, 6)[0]
            end_ms = struct.unpack_from("<I", rec, 8)[0]
            trade_code = struct.unpack_from("<H", rec, 12)[0]
            o = struct.unpack_from("<f", rec, 14)[0]
            h = struct.unpack_from("<f", rec, 18)[0]
            lo = struct.unpack_from("<f", rec, 22)[0]
            c = struct.unpack_from("<f", rec, 26)[0]
            settle = struct.unpack_from("<f", rec, 30)[0]
            vol = struct.unpack_from("<f", rec, 34)[0]
            cum_vol = struct.unpack_from("<f", rec, 38)[0]
            oi_chg = struct.unpack_from("<f", rec, 42)[0]
            oi = struct.unpack_from("<f", rec, 46)[0]
            rows.append((cal_code, start_ms, end_ms, trade_code, o, h, lo, c,
                         settle, vol, cum_vol, oi_chg, oi))
        df = pd.DataFrame(rows, columns=[
            "cal_code", "start_ms", "end_ms", "trade_code", "open", "high",
            "low", "close", "settle", "volume", "cum_volume", "oi_change",
            "open_oi",
        ])
        df["contract"] = name
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


def add_datetime_cols(df: pd.DataFrame) -> pd.DataFrame:
    """Add cal_date, trade_date and bar_start (calendar local time)."""
    df["cal_date"] = df["cal_code"].map(date_from_code)
    df["trade_date"] = df["trade_code"].map(date_from_code)
    df["bar_start"] = [
        datetime.combine(cal, datetime.min.time()) + timedelta(milliseconds=int(ms))
        for cal, ms in zip(df["cal_date"], df["start_ms"])
    ]
    return df


if __name__ == "__main__":
    import sys
    p = Path(sys.argv[1] if len(sys.argv) > 1 else
             r"E:\application\心忆交易导师(期货版)\Data\jm\jm_20250801.min")
    df = parse_file(p)
    df = add_datetime_cols(df)
    print("records:", len(df), "contracts:", df["contract"].unique().tolist())
    print(df.head(3).to_string())
