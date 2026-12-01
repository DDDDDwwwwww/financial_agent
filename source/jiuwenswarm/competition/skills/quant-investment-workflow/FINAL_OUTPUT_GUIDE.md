# Final Output Guide

`final_output.py` 只整理现有量化结果，不修改因子、选股或仓位。

最终目录：

```text
<output>/final/
├── report/
│   └── quantitative_investment_report.md
├── submission/
│   ├── Portfolio.json
│   ├── submission_validation.json
│   └── 个股投资研报/
│       └── <股票代码>.md
├── portfolio/
│   ├── portfolio_detail.csv
│   ├── competition_portfolio.csv
│   └── competition_portfolio_validation.json
├── evidence/
├── resources/
└── final_summary.json
```

其中赛事官方样例对应的核心提交结果是：

- `submission/Portfolio.json`
- `submission/个股投资研报/<股票代码>.md`

总量化报告位于：

- `report/quantitative_investment_report.md`

重新整理已有结果：

```bash
python scripts/final_output.py --mode live --output output/final-run
```
