# 心忆 .min 二进制格式（已逆向验证）

文件为小端序，每天一个文件（如 `jm_20250801.min`），一个文件可含当日多个合约。

## 布局

1. 文件头：`uint32 n_contracts`
2. 合约目录项，每个合约：
   - `uint16 name_len`
   - 合约名 `UTF-16LE`（`name_len` 字节）
   - `5 × uint32 = (0, 0, offset, 1, count)`
3. 每个合约的 section：
   - 动态长度头部，长度用下一合约 offset 反推：
     `header_len = next_offset - offset - count * 67`（最后一个合约用文件末尾）
   - `count × 67` 字节分钟记录

## 分钟记录（67 字节）

| 偏移 | 类型 | 含义 |
|---|---|---|
| 0 | uint16 | cal_date_code，距纪元天数 |
| 2 | uint32 | start_ms，当日零点起毫秒 |
| 6 | uint16 | cal_date_code2 |
| 8 | uint32 | end_ms |
| 12 | uint16 | trade_date_code，交易日天数 |
| 14 | float32 | open |
| 18 | float32 | high |
| 22 | float32 | low |
| 26 | float32 | close |
| 30 | float32 | settle |
| 34 | float32 | volume |
| 38 | float32 | cum_volume |
| 42 | float32 | oi_change |
| 46 | float32 | open_oi |
| 50 | uint32 | flag |
| 54 | uint32 | tick_time |
| 58 | float32 | 未知 |
| 62 | float32 | 未知 |
| 66 | uint8 | tail |

时间纪元：`1990-01-01`。`cal_date` 是自然日，`trade_date` 是交易日（夜盘属于次日）。

## 已知坑

- 文件内常含 `*9999` 占位合约，选主力前必须过滤。
- 主连筛选：按 `last cum_volume` 降序，再按 `last open_oi` 降序取第一；
  与天勤 KQ 主连在焦煤 1000 个共同交易日 100% 一致（2026-08 实测）。
- 完整交易日规则：首 bar 为 21:00 或 09:00，末 bar 为 14:55；节假日次日可能无夜盘。
- 夜盘跨自然日，任何匹配/聚合都必须用 `trade_date` 或 `bar_start`（日历时间轴），
  不要用“自然日 + 固定 21:00”拼完整 datetime 去匹配。
- 与天勤 KQ 交叉验证（2026-08 焦煤 30 日 5m 实测）：零差异 bar 约 56%；
  差异几乎全部在 open 字段（约 44% 的 bar 恰差 1 跳 0.5，段首根 open 最大差 5）；
  high 差异约 0.4%、low 约 0.5%、close 仅约 0.05%（max 0.5）。
  主力切换日附近另有映射口径差异；成交量口径不同，不比较 volume。
  策略只用 close/high/low 判定时影响可忽略；若在 open 成交或依赖每根 open，需注意。
  根因已字节级证实：解析与原始字节完全一致；天勤 KQ.m 的 open 在约 99% 的 bar 等于其上一根 close
  （边界无独立首笔价时沿用上一根收盘），心忆 open 记录边界后首个 tick，因此在价格于边界变动的
  bar 上两套数据差 1 跳。这是数据源口径差异，不是解析错误，无法靠改解析消除。
- Windows 上运行 Python 脚本前设 `PYTHONUTF8=1`，避免中文路径乱码；
  不要把含中文的脚本经 PowerShell 管道喂给 python。
