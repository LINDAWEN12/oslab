# Mini AgentOS

面向课程 AgentOS/AIOS 大作业的轻量 Agent 运行内核：SQLite 状态与快照、工具注册与权限、三层记忆、调度、IPC 和论文跟踪演示。

## Setup（Windows）

对照实验：`python -m experiments.run --samples 20 --output experiments/results.csv`。
默认用内置 fixture（`--source mock`，离线可复现）；`--source arxiv` 先抓真实 arXiv 论文（带缓存/限速/断网降级）再复算指标，"真实但可复现"。


