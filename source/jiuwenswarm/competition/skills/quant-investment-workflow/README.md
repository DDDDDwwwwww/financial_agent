# openJiuwen / JiuwenSwarm 量化投资工作流

本项目面向 **CCF BDCI 2026「基于 JiuwenSwarm 的 Agent 金融分析报告生成」**赛题。工作流在组委会指定的 49 只上市公司范围内进行数据审计、PIT（Point-in-Time）多因子评分、股票选择、仓位配置、历史回测/正式 live 组合生成，并整理完整量化投资报告与赛事提交文件。

> 本仓库中的量化结果仅用于算法竞赛和研究验证，不构成现实投资建议。

## 1. 项目结构

```text
quant-investment-workflow-simple-final/
├── README.md
├── requirements.txt
├── SKILL.md
├── agents/
│   └── openai.yaml
├── scripts/
│   ├── run_workflow.py       # 完整工作流入口
│   ├── data_skill.py         # 数据标准化与质量检查
│   ├── factor_skill.py       # PIT 多因子与 Alpha 计算
│   ├── portfolio_skill.py    # 选股、仓位和组合约束
│   ├── backtest.py           # 20 个交易日样本外回测
│   ├── final_output.py       # 最终报告与官方提交结构整理
│   ├── stage_logger.py       # 资源消耗日志
│   └── universe.py           # 官方 49 只股票池
├── references/
│   └── artifacts.md
└── output/
    └── <run-name>/
```

## 2. 运行环境

推荐环境：

- Python 3.10–3.12
- Windows / Linux 均可
- CPU 可完成确定性量化计算；GPU 非必需

安装依赖：

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux/macOS
# source .venv/bin/activate

pip install -r requirements.txt
```

若 `pyarrow` 缺失，Parquet 文件写出会失败；请确认 `pip install -r requirements.txt` 已成功完成。

一键安装：Windows PowerShell 运行 `.\setup.ps1`；Linux/macOS 运行
`chmod +x setup.sh run.sh && ./setup.sh`。

## 3. 数据准备

### 3.1 因子数据目录

`--factor-data-dir` 指向比赛数据目录，例如：

```text
data_only_related_Co/
├── TRD_Co.csv
├── TRD_Dalyr.csv
├── TRD_Index.csv
├── TRD_Cptl.csv
├── FS_Combas.csv
├── FS_Comins.csv
├── FS_Comscfd.csv
├── FI_T1.csv
├── ...
└── 其他因子数据文件
```

其中 `TRD_Dalyr.csv` 是因子计算和回测所使用的行情真值源。

### 3.2 `--input` 日行情接口文件

`--input` 需要提供已经标准化的 `stock_daily.csv`。该文件用于数据接口审计，并必须与 `TRD_Dalyr.csv` 中相同股票、日期的行情一致。

至少需要以下字段：

```text
date, code, open, high, low, close, volume, amount,
return, adj_close, market_type, trade_status, pre_close,
change_ratio, limit_down, limit_up
```

股票代码统一为六位字符串，例如 `300750`。

## 4. 执行方法

### 4.1 正式比赛组合（live 模式）

正式提交时使用 `live` 模式。该模式只使用形成日及以前的信息，不读取未来 20 日收益：

完成一键安装后，Windows 可直接运行：

```powershell
.\run.ps1 -Input C:\path\stock_daily.csv -FactorDataDir C:\path\data_only_related_Co
```

Linux/macOS：

```bash
./run.sh /path/stock_daily.csv /path/data_only_related_Co live output/final-run
```

```bash
python scripts/run_workflow.py \
  --mode live \
  --input /path/to/stock_daily.csv \
  --factor-data-dir /path/to/data_only_related_Co \
  --benchmark-code 000300 \
  --output output/final-run
```

Windows PowerShell：

```powershell
python scripts/run_workflow.py `
  --mode live `
  --input C:\path\to\stock_daily.csv `
  --factor-data-dir C:\path\to\data_only_related_Co `
  --benchmark-code 000300 `
  --output output\final-run
```

### 4.2 历史回测（backtest 模式）

```bash
python scripts/run_workflow.py \
  --mode backtest \
  --input /path/to/stock_daily.csv \
  --factor-data-dir /path/to/data_only_related_Co \
  --benchmark-code 000300 \
  --test-days 20 \
  --output output/backtest-run
```

### 4.3 只重新生成最终报告/提交文件

若量化结果已经运行完成，只需要重新整理报告和官方提交文件，无需重新计算因子：

```bash
python scripts/final_output.py \
  --mode live \
  --output output/final-run
```

## 5. 关键参数说明

| 参数 | 含义 | 当前默认值 |
|---|---|---:|
| `--mode` | `live` 正式组合；`backtest` 历史回测 | `backtest` |
| `--formation-date` | 指定组合形成日；未指定时 live 使用最新可用交易日 | 自动 |
| `--test-days` | backtest 样本外交易日数 | 20 |
| `--top-n` | 最大选股数量 | 4 |
| `--weight-method` | `equal` / `score` / `risk_adjusted` | `risk_adjusted` |
| `--max-weight` | 单只股票最大仓位 | 0.12 |
| `--max-sector-weight` | 单板块最大仓位 | 0.24 |
| `--gross-exposure` | 最大股票总仓位 | 1.0 |
| `--selection-score` | `alpha_score_20d` / `composite_score` | `alpha_score_20d` |
| `--benchmark-code` | 市场基准代码 | `000300` |
| `--benchmark-fallback` | 基准缺失时处理方式 | `error` |
| `--token-usage-file` | JiuwenSwarm 请求级真实 Token usage JSON | 未提供 |
| `--resource-sample-interval` | CPU/GPU/内存连续采样间隔（秒） | 0.25 |

如正式作品使用了非默认参数，请以实际运行命令和 `run_summary.json` 为准，不要只依赖默认值。

### 5.1 请求级 Token 用量

JiuwenSwarm 应在完成请求后导出真实 usage JSON，并通过
`--token-usage-file <path>` 传入。兼容字段包括 `input_tokens` / `output_tokens`
/ `total_tokens`（也支持 OpenAI 风格的 `prompt_tokens` / `completion_tokens`）。
也可以设置 `JIUWENSWARM_TOKEN_USAGE_JSON` 或
`JIUWENSWARM_TOKEN_USAGE_FILE`。未提供 usage 时日志写入 `null` 和
`status: not_provided`，不会把缺失值伪装成 0。

## 6. 决策流程

```text
官方股票池
  ↓
数据清洗与一致性检查
  ↓
PIT 时点控制
  ↓
多因子构建与板块内评分
  ↓
Alpha 排序
  ↓
风险约束
  ↓
股票选择
  ↓
仓位配置
  ↓
完整量化投资报告 + 官方 Portfolio.json
```

报告生成层只解释并整理已经生成的量化结果，不会重新选择股票或修改持仓比例。

## 7. 最终输出与赛事提交格式

完成 `live` 运行后，重点查看：

```text
output/final-run/final/
├── report/
│   └── quantitative_investment_report.md
├── submission/
│   ├── Portfolio.json
│   ├── submission_validation.json
│   └── 个股投资研报/
│       ├── 300750.md
│       ├── ...
│       └── <股票代码>.md
├── portfolio/
│   ├── portfolio_detail.csv
│   ├── competition_portfolio.csv      # 兼容/审计文件，不是官方主提交格式
│   └── competition_portfolio_validation.json
├── evidence/
│   └── ...
├── resources/
│   ├── resource_log.json
│   └── workflow_log.json
└── final_summary.json
```

### 7.1 官方投资组合结果：`Portfolio.json`

已按照组委会上传的“赛题二提交样例”对齐为：

```json
{
  "000001": 0.32,
  "000002": 0.40,
  "000003": 0.28
}
```

规则：

- key：六位股票代码字符串；
- value：该股票最终持仓比例，使用 0–1 小数；
- 股票代码必须属于组委会指定上市公司列表；
- 所有股票权重之和不得超过 1；
- 若股票权重之和小于 1，剩余部分视为现金仓位，不单独写 `CASH`；
- `Portfolio.json`、总量化报告以及个股研报中的仓位必须一致。

> 官方样例文件本身使用了尾逗号形式；本项目输出严格合法 JSON，不保留尾逗号，以便评测程序可直接解析。

### 7.2 个股投资研报

官方样例同时包含：

```text
个股投资研报/<股票代码>.md
```

本项目会为最终组合中的每只股票自动生成对应 Markdown 个股研报，内容包括最终仓位、Alpha/综合因子/风险指标、入选原因、仓位依据和风险评估。

## 8. 资源消耗日志

资源日志保持现有实现，位于：

```text
output/<run-name>/final/resources/resource_log.json
output/<run-name>/final/resources/workflow_log.json
```

记录包括量化流水线各阶段耗时、连续 CPU/内存采样、可用时的 GPU/显存峰值，以及 JiuwenSwarm 请求级 Token 字段。确定性 Python 子阶段仍单独记录 Token 为 0；请求级 usage 未注入时记录为 `null`，不会混淆两者。

通过 JiuwenSwarm 执行时，工作流会在输出目录的父目录生成
`.jiuwenswarm-artifacts.json`。框架在请求结束后自动把真实请求级 Token、
端到端耗时和资源峰值合并进 `resource_log.json`，并刷新最终报告的资源区块。
该清单中的路径只能位于当前可信工作区内。

## 9. 结果校验

正式提交前至少检查：

1. `run_summary.json` 中 `status` 为 `completed`；
2. `factor_validation_new.json` 中工程/PIT 校验通过；
3. `final/submission/submission_validation.json` 中组合验证通过；
4. `Portfolio.json` 的所有代码都在官方上市公司列表中；
5. `Portfolio.json` 权重和不超过 1；
6. `Portfolio.json` 与 `quantitative_investment_report.md` 的最终持仓一致；
7. 使用正式评测允许的数据截止日重新执行 live 模式。

## 10. 常见问题

### Q1：为什么 `Portfolio.json` 中没有现金？

官方样例只列股票代码和股票仓位。若股票仓位总和低于 1，差额即为现金，不写入伪股票代码 `CASH`。

### Q2：为什么还保留 `competition_portfolio.csv`？

该 CSV 是旧版工作流的兼容和审计文件。正式结果以官方样例对应的 `final/submission/Portfolio.json` 为准。

### Q3：报告与 Portfolio.json 会不会不一致？

二者都直接来自同一个 `portfolio_result.csv` / `final_summary.json`，报告生成模块不会修改仓位；同时生成 `submission_validation.json` 用于提交前审计。

### Q4：为什么 GPU 指标可能为 N/A？

确定性量化阶段可完全在 CPU 上运行。机器不存在可用 NVIDIA GPU 或未安装 `nvidia-smi` 时，GPU/显存字段为 N/A 属正常情况。

### Q5：如何只修改报告格式而不重跑量化？

运行：

```bash
python scripts/final_output.py --mode live --output output/final-run
```

## 11. 复现建议

为保证第三方复现，提交时建议同时保存：

- 本项目完整代码；
- `requirements.txt`；
- 实际使用的数据说明；
- 实际运行命令；
- `run_summary.json`；
- `factor_validation_new.json`；
- `final/submission/Portfolio.json`；
- `final/report/quantitative_investment_report.md`；
- `final/resources/resource_log.json`。

正式评测组合应以最新允许数据重新运行产生的结果为准。
