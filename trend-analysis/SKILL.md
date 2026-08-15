---
name: trend-analysis
description: 期货趋势综合分析。当用户询问中国商品期货/股指期货品种（沪铜、螺纹钢、焦煤、原油、黄金、豆粕等）的趋势方向、走势分析、多空判断、趋势强度、支撑压力位，或需要基于日线/4H/1H K 线进行技术指标分析时使用。Use when users ask about Chinese futures trend direction, market analysis, bullish/bearish judgment, trend strength, or support/resistance levels.
---

# Trend Analysis（期货趋势分析）

真实数据优先：任何分析必须基于真实 K 线数据，禁止用模拟数据冒充真实分析。

## 工作流

1. 抓取真实行情：使用 `scripts/fetch_market_data.py` 从新浪期货公开接口抓取日线/4H/1H 数据并输出 CSV。

   ```
   python "C:\Users\mumu\.codex\skills\trend-analysis\scripts\fetch_market_data.py" --variety 焦煤 --output-dir <数据目录> --timeframes 日线,4H,1H
   ```

   抓取后检查脚本输出摘要：最新日期、数据新鲜度、快照交叉校验。盘中日线若缺少当日数据，脚本会自动用分钟线聚合当日日 K（前一日 21:00 夜盘 + 当日日盘）。抓取失败或数据为空时向用户说明并停止，不要用模拟数据兜底。

2. 单周期分析：

   ```
   python "C:\Users\mumu\.codex\skills\trend-analysis\scripts\trend_analysis.py" analyze --variety 焦煤 --input <数据目录>\焦煤_日线.csv --timeframes 日线 --mode text
   ```

3. 真多周期分析（日线定主方向，4H/1H 各自独立计算后共振）：

   ```
   python "C:\Users\mumu\.codex\skills\trend-analysis\scripts\trend_analysis.py" analyze --variety 焦煤 --inputs <日线csv>,<4Hcsv>,<1Hcsv> --timeframes 日线,4H,1H --mode text
   ```

4. 输出模式：`text` 对话式研判；`json` 标准化信号；`report` HTML 报告（均可加 `--output` 写文件）。

## 强制规则

- 只使用真实数据；`--sample` 仅用于功能测试，输出中必须注明模拟数据。
- 不使用会自动回退到 mock 的数据源流程；本 skill 脚本没有 `--source auto` 模式。
- 多周期分析必须为每个周期分别喂数据（`--inputs`），不要把 `--timeframes` 当作标签。
- 每份输出必须包含“仅供参考，不构成投资建议”免责声明。
- 最新数据必须核对新鲜度：盘中任务应含当日数据；新浪日线接口盘中不更新，需用分钟线聚合当日日 K。

## 参考文档

- `references/data-sources.md`：新浪数据接口、品种映射、交易日/夜盘规则、新鲜度校验、常见坑。
- `references/trend-methodology.md`：方向判定、强度评分、支撑压力位、多周期共振规则。

## 依赖

- Python 3.10+
- pandas、numpy（如缺失，先执行 `pip install pandas numpy`；抓取脚本只用标准库）
