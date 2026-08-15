# mumu_skills

个人 Codex 技能集合，用于保存和分发我自己安装、修改或创建的 Codex skills。

## 当前包含

| 目录 | 用途 |
| --- | --- |
| `a-stock-data` | A 股行情、财务、资金面、公告、ETF 期权等数据获取 |
| `tqsdk-trading-and-data` | TqSdk 期货行情、历史数据、交易与回测工作流 |
| `trend-analysis` | 商品期货 / 股指期货趋势综合分析与报告生成 |
| `xinyi-kline` | 心忆复盘 `.min` 二进制 K 线转换及主连数据处理 |

每个 skill 目录内的 `SKILL.md` 是 Codex 读取的入口说明，`references` 和 `scripts` 存放配套知识库与可执行脚本。

## 安装

1. 克隆本仓库：

   ```bash
   git clone git@github.com:Sekight/mumu_skills.git
   ```

2. 将需要的 skill 目录复制到 Codex skills 目录：

   ```text
   C:\Users\mumu\.codex\skills\
   ```

   例如：

   ```powershell
   Copy-Item -Recurse .\a-stock-data C:\Users\mumu\.codex\skills\
   ```

3. 重启 Codex 后，对应 skill 即可被自动发现。

## 新增技能约定

- 新增 skill 时，在仓库根目录建立与技能同名的目录。
- 每个 skill 目录必须包含 `SKILL.md`。
- 不提交 `__pycache__`、`*.pyc`、`.env`、密钥或日志文件。
