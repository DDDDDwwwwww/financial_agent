# 伯克希尔哈撒韦队参赛作品

本目录包含基于修改版 JiuwenSwarm 的量化投资 Agent。框架基线为
`develop@ab8a80af9`，框架扩展提供请求级 Token 聚合、CPU/GPU/内存连续采样、
资源摘要展示以及可信工作区内的通用产物收尾协议。

## 安装

兼容的 openJiuwen agent-core 已固定到提交
`9dbdeacbd12f8f0e833f2c9797ce117471fbe2a7`。不要将依赖改回浮动的
`develop`，否则新版接口可能与本参赛分支不兼容。

Windows PowerShell：

```powershell
.\competition\install.ps1
```

安装脚本会自动把 `quant-investment-workflow` 同步到
`%USERPROFILE%\.jiuwenswarm\agent\workspace\skills`（设置
`JIUWENSWARM_DATA_DIR` 时使用该自定义数据根目录），并验证Web端的Skill扫描路径。
安装或更新完成后需要重启 `jiuwenswarm-start`。

Linux/macOS：

```bash
chmod +x competition/install.sh competition/run_quant.sh
./competition/install.sh
```

## 运行

先在修改版 JiuwenSwarm 中启用 `competition/skills/quant-investment-workflow`，
再向 Agent 发起正式量化任务。也可用以下脚本复现确定性业务流水线：

```bash
./competition/run_quant.sh <stock_daily.csv> <factor-data-dir> live <output-dir>
```

Windows：

```powershell
.\competition\run_quant.ps1 -Input <stock_daily.csv> -FactorDataDir <factor-data-dir> -Mode live -Output <output-dir>
```

正式提交包已附带比赛数据，可在解压后的提交包根目录直接运行：

```powershell
.\source\jiuwenswarm\competition\run_quant.ps1 `
  -Input .\data\competition-data\stock_daily.csv `
  -FactorDataDir .\data\competition-data\data_only_related_Co `
  -Mode live `
  -Output .\output\final-run
```

数据原样存放在 `data/competition-data/`，其中 `DATA_SOURCE.md` 记录数据用途，
`SHA256SUMS.txt` 提供逐文件完整性校验。重新构建提交包时可指定数据目录：

```powershell
.\competition\build_submission.ps1 `
  -TeamName '伯克希尔哈撒韦' `
  -CompetitionDataDir 'D:\competition-data'
```

正式结果位于输出目录的 `final/` 下。通过 Agent 执行时，JiuwenSwarm 会在请求
结束后将真实请求 Token 和端到端资源峰值自动合并到资源日志及量化报告中。

Web端可直接输入：

```text
使用 $quant-investment-workflow，以 live 模式生成正式投资组合和报告。
```

最终报告的 `Agent 端到端资源消耗` 区块会显示整次Web对话请求的输入、输出和
总Token；确定性Python子阶段仍单独保留为0，二者不会混淆。

提交包内的数据是本次工作流的数据来源，仍须满足 Skill README 中的字段、股票池
和行情一致性要求。若赛事数据许可限制再次分发，应在正式提交前移除 `data/`，并按
组委会要求改为提供官方下载或放置说明。

## Final submission rebuild

The bundled data is lawful competition material and is retained under `data/competition-data/`. Regenerate the final deliverables:

```powershell
.\source\jiuwenswarm\competition\reproduce_submission.ps1 -PriceInput .\data\competition-data\stock_daily.csv -FactorDataDir .\data\competition-data\data_only_related_Co -OutputRoot .\reproduction-output
```

Build the archive:

```powershell
.\source\jiuwenswarm\competition\build_submission.ps1 -TeamName '伯克希尔哈撒韦' -CompetitionDataDir .\data\competition-data -DeliverableSource .\reproduction-output\final
```