#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
trend_analysis.py
期货趋势分析（Codex 版）。

- 单周期分析：--input <csv> --timeframes 日线
- 真多周期分析：--inputs <日线csv>,<4Hcsv>,<1Hcsv> --timeframes 日线,4H,1H
- 输出：text / json / report

用法示例：
    python trend_analysis.py analyze --variety 焦煤 --input 焦煤_日线.csv --timeframes 日线 --mode text
    python trend_analysis.py analyze --variety 焦煤 --inputs 焦煤_日线.csv,焦煤_4H.csv,焦煤_1H.csv --timeframes 日线,4H,1H --mode json --output signal.json
"""

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd

VERSION = "v1.2.0"
MIN_DATA_LENGTH = 60
JSON_SCHEMA_VERSION = "2.0.0"

MA_PERIODS = [5, 10, 20, 60]
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9
BOLL_PERIOD = 20
BOLL_STD = 2
SAR_STEP = 0.02
SAR_MAX = 0.2
OBV_SMOOTH_PERIOD = 10

PERIOD_WEIGHTS = {"日线": 0.5, "4H": 0.3, "1H": 0.2}


# ---------------------------------------------------------------------------
# 数据加载与校验
# ---------------------------------------------------------------------------

def read_csv(path: str) -> pd.DataFrame:
    """读取 CSV，兼容 utf-8-sig 与 gb18030。"""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"CSV 文件不存在：{p}")
    last_error = None
    for enc in ("utf-8-sig", "gb18030"):
        try:
            df = pd.read_csv(p, encoding=enc)
            df.columns = [c.strip().lower() for c in df.columns]
            return df
        except UnicodeDecodeError as exc:
            last_error = exc
    raise ValueError(f"无法解码 CSV：{last_error}")


def validate_dataframe(df: pd.DataFrame, min_rows: int = MIN_DATA_LENGTH) -> pd.DataFrame:
    if df is None or df.empty:
        raise ValueError("数据为空，无法进行趋势分析。")

    required = {"date", "open", "high", "low", "close", "volume"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"数据缺少必需列: {missing}。必需列: {required}")

    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    if df["date"].isna().any():
        raise ValueError("date 列包含无法解析的日期格式。")

    for col in ["open", "high", "low", "close", "volume"]:
        if df[col].isna().any():
            nan_count = df[col].isna().sum()
            print(f"警告: {col} 列包含 {nan_count} 个 NaN 值，将前向/后向填充。")
            df[col] = df[col].ffill().bfill()

    df = df.sort_values("date").reset_index(drop=True)

    if len(df) < min_rows:
        print(
            f"警告: 数据行数 {len(df)} < {min_rows}，"
            f"部分长周期指标（MA60、BOLL、SAR）可能无法计算。"
        )
    return df


def make_mock_df(variety: str, count: int = 120) -> pd.DataFrame:
    np.random.seed(abs(hash(variety)) % (2 ** 31))
    start_price = {"沪铜": 65000.0, "螺纹钢": 3500.0, "焦煤": 1300.0,
                   "原油": 520.0, "黄金": 450.0}.get(variety, 5000.0)
    dates = pd.date_range(end=pd.Timestamp.now(), periods=count, freq="D")
    returns = np.random.normal(0.001, 0.015, count)
    closes = start_price * np.exp(np.cumsum(returns))
    opens = closes * (1 + np.random.normal(0, 0.005, count))
    highs = np.maximum(opens, closes) * (1 + np.abs(np.random.normal(0, 0.01, count)))
    lows = np.minimum(opens, closes) * (1 - np.abs(np.random.normal(0, 0.01, count)))
    volumes = np.random.randint(100000, 500000, count)
    return pd.DataFrame({
        "date": dates,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": volumes,
    })


# ---------------------------------------------------------------------------
# 技术指标
# ---------------------------------------------------------------------------

def add_mas(df: pd.DataFrame) -> pd.DataFrame:
    for p in MA_PERIODS:
        df[f"ma{p}"] = df["close"].rolling(window=p).mean()
    return df


def add_emas(df: pd.DataFrame) -> pd.DataFrame:
    for p in MA_PERIODS:
        df[f"ema{p}"] = df["close"].ewm(span=p, adjust=False).mean()
    return df


def add_macd(df: pd.DataFrame) -> pd.DataFrame:
    ema_fast = df["close"].ewm(span=MACD_FAST, adjust=False).mean()
    ema_slow = df["close"].ewm(span=MACD_SLOW, adjust=False).mean()
    df["macd_dif"] = ema_fast - ema_slow
    df["macd_dea"] = df["macd_dif"].ewm(span=MACD_SIGNAL, adjust=False).mean()
    df["macd_hist"] = 2 * (df["macd_dif"] - df["macd_dea"])
    return df


def add_boll(df: pd.DataFrame) -> pd.DataFrame:
    mid = df["close"].rolling(window=BOLL_PERIOD).mean()
    std = df["close"].rolling(window=BOLL_PERIOD).std()
    df["boll_mid"] = mid
    df["boll_upper"] = mid + BOLL_STD * std
    df["boll_lower"] = mid - BOLL_STD * std
    return df


def add_sar(df: pd.DataFrame) -> pd.DataFrame:
    n = len(df)
    sar = np.zeros(n)
    ep = np.zeros(n)
    af = np.zeros(n)
    trend_dir = np.zeros(n)
    sar[0] = df["low"].iloc[0]
    ep[0] = df["high"].iloc[0]
    af[0] = SAR_STEP
    trend_dir[0] = 1
    for i in range(1, n):
        high, low = df["high"].iloc[i], df["low"].iloc[i]
        prev_high, prev_low = df["high"].iloc[i - 1], df["low"].iloc[i - 1]
        if trend_dir[i - 1] == 1:
            sar[i] = sar[i - 1] + af[i - 1] * (ep[i - 1] - sar[i - 1])
            if low <= sar[i]:
                trend_dir[i] = -1
                sar[i] = ep[i - 1]
                ep[i] = low
                af[i] = SAR_STEP
            else:
                trend_dir[i] = 1
                if high > ep[i - 1]:
                    ep[i] = high
                    af[i] = min(af[i - 1] + SAR_STEP, SAR_MAX)
                else:
                    ep[i] = ep[i - 1]
                    af[i] = af[i - 1]
        else:
            sar[i] = sar[i - 1] + af[i - 1] * (ep[i - 1] - sar[i - 1])
            if high >= sar[i]:
                trend_dir[i] = 1
                sar[i] = ep[i - 1]
                ep[i] = high
                af[i] = SAR_STEP
            else:
                trend_dir[i] = -1
                if low < ep[i - 1]:
                    ep[i] = low
                    af[i] = min(af[i - 1] + SAR_STEP, SAR_MAX)
                else:
                    ep[i] = ep[i - 1]
                    af[i] = af[i - 1]
    df["sar"] = sar
    df["sar_trend"] = trend_dir
    return df


def add_volume_indicators(df: pd.DataFrame) -> pd.DataFrame:
    obv = [0]
    for i in range(1, len(df)):
        if df["close"].iloc[i] > df["close"].iloc[i - 1]:
            obv.append(obv[-1] + df["volume"].iloc[i])
        elif df["close"].iloc[i] < df["close"].iloc[i - 1]:
            obv.append(obv[-1] - df["volume"].iloc[i])
        else:
            obv.append(obv[-1])
    df["obv"] = obv
    df["obv_ma10"] = df["obv"].rolling(window=OBV_SMOOTH_PERIOD).mean()
    df["volume_ma10"] = df["volume"].rolling(window=10).mean()
    df["volume_ratio"] = df["volume"] / df["volume_ma10"]
    df["vpt"] = (df["close"].pct_change().fillna(0) * df["volume"]).cumsum()
    return df


def calculate_all_indicators(df: pd.DataFrame) -> pd.DataFrame:
    df = add_mas(df)
    df = add_emas(df)
    df = add_macd(df)
    df = add_boll(df)
    df = add_sar(df)
    df = add_volume_indicators(df)
    return df


def classify_volume_price(df: pd.DataFrame) -> str:
    if len(df) < 2:
        return "成交量数据不足，无法判断量价关系"
    latest = df.iloc[-1]
    prev = df.iloc[-2]
    price_change = latest["close"] - prev["close"]
    volume_ratio = latest.get("volume_ratio", 1.0)
    if pd.isna(volume_ratio):
        return "成交量数据不足，无法判断量价关系"
    if price_change > 0 and volume_ratio > 1.2:
        return "放量上涨，量价配合偏多"
    if price_change > 0 and volume_ratio < 0.8:
        return "缩量上涨，上涨动能可能减弱"
    if price_change < 0 and volume_ratio > 1.2:
        return "放量下跌，抛压较重"
    if price_change < 0 and volume_ratio < 0.8:
        return "缩量下跌，抛压减弱"
    return "成交量温和，量价关系中性"


# ---------------------------------------------------------------------------
# 趋势判断
# ---------------------------------------------------------------------------

def classify_ma_arrangement(row: pd.Series) -> str:
    if pd.isna(row["ma5"]) or pd.isna(row["ma10"]) or pd.isna(row["ma20"]):
        return "unknown"
    if row["close"] > row["ma5"] > row["ma10"] > row["ma20"]:
        return "bullish_aligned"
    if row["close"] < row["ma5"] < row["ma10"] < row["ma20"]:
        return "bearish_aligned"
    return "entangled"


def classify_macd(row: pd.Series) -> str:
    if pd.isna(row["macd_dif"]):
        return "unknown"
    dif, dea, hist = row["macd_dif"], row["macd_dea"], row["macd_hist"]
    if dif > dea and hist > 0:
        return "golden_cross_above_zero" if dif > 0 else "golden_cross_below_zero"
    if dif < dea and hist < 0:
        return "dead_cross_below_zero" if dif < 0 else "dead_cross_above_zero"
    return "neutral"


def classify_boll(row: pd.Series) -> str:
    if pd.isna(row["boll_upper"]):
        return "unknown"
    c, upper, mid, lower = row["close"], row["boll_upper"], row["boll_mid"], row["boll_lower"]
    if c >= upper:
        return "upper_band"
    if c <= lower:
        return "lower_band"
    return "upper_half" if c > mid else "lower_half"


def determine_direction(row: pd.Series) -> str:
    score = 0.0
    ma_state = classify_ma_arrangement(row)
    macd_state = classify_macd(row)
    boll_state = classify_boll(row)
    sar_trend = row.get("sar_trend", 0)

    if ma_state == "bullish_aligned":
        score += 2
    elif ma_state == "bearish_aligned":
        score -= 2

    if macd_state in ("golden_cross_above_zero", "golden_cross_below_zero"):
        score += 1.5
    elif macd_state in ("dead_cross_below_zero", "dead_cross_above_zero"):
        score -= 1.5

    if boll_state in ("upper_band", "upper_half"):
        score += 1
    elif boll_state in ("lower_band", "lower_half"):
        score -= 1

    if sar_trend == 1:
        score += 1
    elif sar_trend == -1:
        score -= 1

    if score >= 2:
        return "up"
    if score <= -2:
        return "down"
    return "sideways"


def calculate_trend_strength(row: pd.Series, direction: str) -> int:
    if direction == "sideways":
        return 40
    score = 50
    ma_state = classify_ma_arrangement(row)
    macd_state = classify_macd(row)
    boll_state = classify_boll(row)
    sar_trend = row.get("sar_trend", 0)

    if ma_state in ("bullish_aligned", "bearish_aligned"):
        score += 15
    if macd_state in ("golden_cross_above_zero", "dead_cross_below_zero"):
        score += 15
    if boll_state in ("upper_band", "lower_band"):
        score += 10
    if sar_trend != 0:
        score += 10

    ma20 = row.get("ma20", np.nan)
    if not pd.isna(ma20) and ma20 != 0:
        dev = abs(row["close"] - ma20) / ma20
        score += min(int(dev * 1000), 10)
    return max(0, min(100, int(score)))


def strength_level(score: int) -> str:
    if score >= 80:
        return "strong"
    if score >= 60:
        return "moderate"
    if score >= 40:
        return "weak"
    return "neutral"


def chinese_direction(direction: str) -> str:
    return {"up": "上涨", "down": "下跌", "sideways": "震荡"}.get(direction, "未知")


def chinese_strength_level(level: str) -> str:
    return {"strong": "强趋势", "moderate": "中等趋势", "weak": "弱趋势", "neutral": "震荡"}.get(level, "未知")


def calculate_support_resistance(df: pd.DataFrame) -> tuple[list[float], list[float]]:
    latest = df.iloc[-1]
    support, resistance = [], []
    for p in [20, 60]:
        col = f"ma{p}"
        if not pd.isna(latest[col]) and latest[col] > 0:
            (support if latest[col] < latest["close"] else resistance).append(latest[col])
    if not pd.isna(latest["boll_upper"]):
        resistance.append(latest["boll_upper"])
    if not pd.isna(latest["boll_lower"]):
        support.append(latest["boll_lower"])
    recent = df.tail(20)
    support.append(recent["low"].min())
    resistance.append(recent["high"].max())
    fib_high, fib_low = recent["high"].max(), recent["low"].min()
    if fib_high > fib_low:
        diff = fib_high - fib_low
        for ratio in [0.382, 0.5, 0.618]:
            level = fib_high - diff * ratio
            (support if level < latest["close"] else resistance).append(level)
    support = sorted({round(x, 2) for x in support if x > 0 and x < latest["close"]}, reverse=True)[:2]
    resistance = sorted({round(x, 2) for x in resistance if x > 0 and x > latest["close"]})[:2]
    return support, resistance


def _indicator_texts(row: pd.Series) -> tuple[str, str, str]:
    ma_state = classify_ma_arrangement(row)
    macd_state = classify_macd(row)
    boll_state = classify_boll(row)
    ma_text = {
        "bullish_aligned": "多头排列，价格站上短期均线",
        "bearish_aligned": "空头排列，价格位于短期均线下方",
        "entangled": "均线缠绕，方向不明",
        "unknown": "均线数据不足",
    }[ma_state]
    macd_text = {
        "golden_cross_above_zero": "零轴上方金叉，动能偏多",
        "golden_cross_below_zero": "零轴下方金叉，反弹信号",
        "dead_cross_below_zero": "零轴下方死叉，动能偏空",
        "dead_cross_above_zero": "零轴上方死叉，回调信号",
        "neutral": "MACD 走平，动能不明",
        "unknown": "MACD 数据不足",
    }[macd_state]
    boll_text = {
        "upper_band": "价格沿布林带上轨运行，强势",
        "lower_band": "价格沿布林带下轨运行，弱势",
        "upper_half": "价格位于布林带中上轨道",
        "lower_half": "价格位于布林带中下轨道",
        "unknown": "布林带数据不足",
    }[boll_state]
    return ma_text, macd_text, boll_text


def analyze_trend(variety: str, df: pd.DataFrame, timeframe: str) -> dict:
    df = calculate_all_indicators(df)
    latest = df.iloc[-1]
    direction = determine_direction(latest)
    strength = calculate_trend_strength(latest, direction)
    level = strength_level(strength)
    support, resistance = calculate_support_resistance(df)
    ma_text, macd_text, boll_text = _indicator_texts(latest)
    vol_text = classify_volume_price(df)

    reasoning = (
        f"{timeframe}方向为{chinese_direction(direction)}，"
        f"强度 {strength}/100（{chinese_strength_level(level)}）。"
        f"MA 状态为{ma_text}；MACD 呈现{macd_text}；布林带状态为{boll_text}。"
    )
    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "variety": variety,
        "variety_name": variety,
        "timeframes": [timeframe],
        "direction": direction,
        "direction_cn": chinese_direction(direction),
        "trend_strength": strength,
        "strength_level": level,
        "strength_level_cn": chinese_strength_level(level),
        "support_levels": support,
        "resistance_levels": resistance,
        "current_price": round(latest["close"], 2),
        "latest_date": str(latest["date"].date()) if isinstance(latest["date"], pd.Timestamp) else str(latest["date"]),
        "indicator_summary": {"ma": ma_text, "macd": macd_text, "boll": boll_text},
        "volume_price_relation": vol_text,
        "reasoning": reasoning,
        "risk_notes": _risk_notes(level, support, resistance),
        "confidence": "HIGH" if strength >= 80 else ("MEDIUM" if strength >= 60 else "LOW"),
    }


def _risk_notes(level: str, support: list, resistance: list) -> str:
    if level == "strong":
        return (f"强趋势行情中追涨杀跌风险较高，关注支撑位 {support[0] if support else '附近'} "
                f"的有效性，跌破可能转弱。")
    if level == "moderate":
        return f"趋势存在但需警惕回调，若跌破 {support[0] if support else '关键支撑'} 可能转弱。"
    if level == "weak":
        return "趋势方向不明，可能处于转折或整理阶段，存在假突破风险。"
    return "震荡行情中方向不明确，追涨杀跌风险较高，等待突破信号确认。"


def combine_results(results: list[dict], timeframes: list[str]) -> dict:
    daily = next((r for r in results if r["timeframes"][0] == "日线"), results[0])
    others = [r for r in results if r is not daily]

    if daily["direction"] == "up" and any(r["direction"] == "up" for r in others):
        direction = "up"
    elif daily["direction"] == "down" and any(r["direction"] == "down" for r in others):
        direction = "down"
    else:
        direction = "sideways"

    weights = []
    total = 0.0
    for r in results:
        w = PERIOD_WEIGHTS.get(r["timeframes"][0], 1.0 / len(results))
        weights.append(w)
        total += w
    weights = [w / total for w in weights]
    strength = int(round(sum(r["trend_strength"] * w for r, w in zip(results, weights))))
    strength = max(0, min(100, strength))
    level = strength_level(strength)

    period_lines = "；".join(
        f"{r['timeframes'][0]} {r['direction_cn']}（{r['trend_strength']}/100）"
        for r in results
    )
    consensus = all(r["direction"] == daily["direction"] for r in results)
    reasoning = (
        f"多周期综合：{period_lines}。日线定主方向为{chinese_direction(direction)}，"
        f"综合强度 {strength}/100（{chinese_strength_level(level)}），"
        f"多周期方向{'一致' if consensus else '存在分歧'}。"
    )

    return {
        "schema_version": JSON_SCHEMA_VERSION,
        "variety": daily["variety"],
        "variety_name": daily["variety_name"],
        "timeframes": timeframes,
        "direction": direction,
        "direction_cn": chinese_direction(direction),
        "trend_strength": strength,
        "strength_level": level,
        "strength_level_cn": chinese_strength_level(level),
        "support_levels": daily["support_levels"],
        "resistance_levels": daily["resistance_levels"],
        "current_price": daily["current_price"],
        "latest_date": max(r["latest_date"] for r in results),
        "indicator_summary": daily["indicator_summary"],
        "volume_price_relation": daily["volume_price_relation"],
        "periods": [
            {
                "timeframe": r["timeframes"][0],
                "direction": r["direction"],
                "direction_cn": r["direction_cn"],
                "trend_strength": r["trend_strength"],
                "strength_level": r["strength_level"],
                "support_levels": r["support_levels"],
                "resistance_levels": r["resistance_levels"],
                "latest_date": r["latest_date"],
                "indicator_summary": r["indicator_summary"],
            }
            for r in results
        ],
        "reasoning": reasoning,
        "risk_notes": _risk_notes(level, daily["support_levels"], daily["resistance_levels"]),
        "confidence": "HIGH" if (strength >= 80 and consensus) else ("MEDIUM" if strength >= 60 else "LOW"),
    }


# ---------------------------------------------------------------------------
# 输出
# ---------------------------------------------------------------------------

def format_text(result: dict, data_source: str) -> str:
    lines = [
        f"【{result['variety']} 趋势分析】",
        f"数据日期：{result['latest_date']}",
        f"分析周期：{' / '.join(result['timeframes'])}",
        f"最新价格：{result['current_price']}",
        f"趋势方向：{result['direction_cn']}",
        f"趋势强度：{result['trend_strength']}/100（{result['strength_level_cn']}）",
        f"关键支撑位：{' / '.join(str(x) for x in result['support_levels']) if result['support_levels'] else '暂不明显'}",
        f"关键压力位：{' / '.join(str(x) for x in result['resistance_levels']) if result['resistance_levels'] else '暂不明显'}",
        "指标依据（日线）：",
        f"  - MA：{result['indicator_summary']['ma']}",
        f"  - MACD：{result['indicator_summary']['macd']}",
        f"  - BOLL：{result['indicator_summary']['boll']}",
        f"  - 量价：{result.get('volume_price_relation', '未分析')}",
    ]
    if result.get("periods"):
        lines.append("周期明细：")
        for p in result["periods"]:
            lines.append(f"  - {p['timeframe']}：{p['direction_cn']}（{p['trend_strength']}/100）")
    lines.extend([
        "综合研判：",
        f"  {result['reasoning']}",
        "风险提示：",
        f"  {result['risk_notes']}",
        f"数据来源：{data_source}",
        "⚠️ 仅供参考，不构成投资建议。",
    ])
    return "\n".join(lines)


def format_json(result: dict, data_source: str) -> dict:
    ts = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=8)))
    return {
        "schema_version": result.get("schema_version", JSON_SCHEMA_VERSION),
        "signal_id": f"TA-{result['variety']}-{ts.strftime('%Y%m%d')}-001",
        "timestamp": ts.isoformat(),
        "variety": result["variety"],
        "variety_name": result["variety_name"],
        "timeframes": result["timeframes"],
        "direction": "LONG" if result["direction"] == "up" else ("SHORT" if result["direction"] == "down" else "NEUTRAL"),
        "trend_strength": result["trend_strength"],
        "strength_level": result["strength_level"],
        "support_levels": result["support_levels"],
        "resistance_levels": result["resistance_levels"],
        "current_price": result["current_price"],
        "latest_date": result["latest_date"],
        "indicator_summary": result["indicator_summary"],
        "periods": result.get("periods", []),
        "volume_price_relation": result.get("volume_price_relation", ""),
        "data_source": data_source,
        "confidence": result["confidence"],
        "reasoning": result["reasoning"],
        "risk_notes": result["risk_notes"],
        "disclaimer": "本信号仅供学习与参考，不构成任何投资建议。期货交易具有高风险性，可能导致本金全部损失。",
    }


def format_html(result: dict, template_path: str) -> str:
    if not Path(template_path).exists():
        raise FileNotFoundError(f"HTML 模板不存在: {template_path}")
    template = Path(template_path).read_text(encoding="utf-8")
    direction_color = {"up": "#059669", "down": "#dc2626", "sideways": "#d97706"}.get(
        result["direction"], "#6b7280"
    )
    placeholders = {
        "{{variety}}": result["variety"],
        "{{timeframes}}": " / ".join(result["timeframes"]),
        "{{current_price}}": str(result["current_price"]),
        "{{latest_date}}": result["latest_date"],
        "{{direction}}": result["direction_cn"],
        "{{direction_color}}": direction_color,
        "{{trend_strength}}": str(result["trend_strength"]),
        "{{strength_level}}": result["strength_level_cn"],
        "{{support_levels}}": " / ".join(str(x) for x in result["support_levels"]) if result["support_levels"] else "暂不明显",
        "{{resistance_levels}}": " / ".join(str(x) for x in result["resistance_levels"]) if result["resistance_levels"] else "暂不明显",
        "{{ma_summary}}": result["indicator_summary"]["ma"],
        "{{macd_summary}}": result["indicator_summary"]["macd"],
        "{{boll_summary}}": result["indicator_summary"]["boll"],
        "{{reasoning}}": result["reasoning"],
        "{{risk_notes}}": result["risk_notes"],
        "{{confidence}}": result["confidence"],
        "{{generated_at}}": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    for key, value in placeholders.items():
        template = template.replace(key, value)
    return template


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="trend_analysis", description="期货趋势分析（Codex 版）")
    sub = p.add_subparsers(dest="tool", required=True, metavar="<tool>")
    analyze = sub.add_parser("analyze", help="执行趋势分析")
    analyze.add_argument("--variety", required=True, help="品种名称，如 焦煤、沪铜")
    analyze.add_argument("--input", help="单周期 CSV 文件路径")
    analyze.add_argument("--inputs", help="多周期 CSV 路径，逗号分隔，顺序与 --timeframes 一致")
    analyze.add_argument("--timeframes", default="日线,4H,1H", help="分析周期，逗号分隔")
    analyze.add_argument("--mode", default="text", choices=["text", "json", "report"], help="输出模式")
    analyze.add_argument("--output", help="输出文件路径")
    analyze.add_argument("--template", help="HTML 模板路径（默认使用 skill 内置模板）")
    analyze.add_argument("--sample", action="store_true", help="使用内置模拟数据，仅用于功能测试")
    analyze.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    return p


def main() -> int:
    args = _build_parser().parse_args()
    if args.tool != "analyze":
        print(f"未知工具: {args.tool}")
        return 1

    template_path = args.template or str(
        Path(__file__).resolve().parent.parent / "assets" / "report-template.html"
    )
    timeframes = [t.strip() for t in args.timeframes.split(",") if t.strip()]
    data_source = "CSV 真实数据" if not args.sample else "模拟数据（仅供测试）"

    if args.sample:
        df = validate_dataframe(make_mock_df(args.variety))
        result = analyze_trend(args.variety, df, timeframes[0] if timeframes else "日线")
        if len(timeframes) > 1:
            results = [analyze_trend(args.variety, df, tf) for tf in timeframes]
            result = combine_results(results, timeframes)
    elif args.inputs:
        paths = [x.strip() for x in args.inputs.split(",") if x.strip()]
        if len(paths) != len(timeframes):
            print(f"错误：--inputs 数量（{len(paths)}）与 --timeframes 数量（{len(timeframes)}）不一致")
            return 1
        results = []
        for path, tf in zip(paths, timeframes):
            df = validate_dataframe(read_csv(path))
            results.append(analyze_trend(args.variety, df, tf))
        result = combine_results(results, timeframes)
    elif args.input:
        tf = timeframes[0] if timeframes else "日线"
        df = validate_dataframe(read_csv(args.input))
        result = analyze_trend(args.variety, df, tf)
        result["timeframes"] = [tf]
    else:
        print("错误：请指定 --input、--inputs 或 --sample")
        return 1

    if args.mode == "text":
        output = format_text(result, data_source)
    elif args.mode == "json":
        output = json.dumps(format_json(result, data_source), ensure_ascii=False, indent=2)
    else:
        output = format_html(result, template_path)

    if args.output:
        Path(args.output).write_text(output, encoding="utf-8")
        print(f"结果已保存至: {args.output}")
    else:
        print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
