# JiuwenSwarm 框架优化说明

## 基线与范围

- 上游仓库：`openJiuwen/jiuwenswarm`
- 基线：`develop@ab8a80af9`
- 参赛分支：`feature/resource-telemetry`
- 协议：Apache License 2.0

## 修改内容

1. 在 Agent 请求执行器中聚合所有 `llm_usage` 事件，记录真实输入、输出和总 Token。
2. 对 AgentServer 进程树连续采样 CPU、系统 CPU 和内存；通过 `nvidia-smi` 采样宿主 GPU 与显存。
3. 按推理、工具调用等阶段聚合耗时、Token和资源峰值，并将摘要发送至Web端。
4. 新增通用产物收尾协议：Skill声明资源日志和报告，框架在请求结束后安全合并最终遥测。
5. 所有产物路径必须处于请求工作区或可信目录，失败不会阻断Agent响应。
6. 一键安装脚本自动部署量化Skill到用户工作区，Web端重启后可直接发现和调用。

## 效果对比

| 能力 | 官方基线 | 本作品 |
|---|---|---|
| 请求Token汇总 | 仅流式usage展示 | 完整聚合、分阶段记录并落盘 |
| CPU/GPU资源 | 无比赛级端到端日志 | 连续采样、峰值和原始样本 |
| Skill结果关联 | 无通用收尾机制 | 请求结束后自动合并日志和报告 |
| Web展示 | Token摘要 | Token及端到端资源摘要 |
| 安全性 | 无产物协议 | 可信根路径校验、失败隔离、幂等更新 |

框架补丁位于提交包 `patches/jiuwenswarm-resource-telemetry.patch`。
