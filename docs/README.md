# Mini AgentOS — 文档索引

> 4 人小组 AgentOS / AIOS 期末大作业。本目录为设计 + 工程文档集合。
> 输入材料：`L10-期末大作业agentos.pptx`（题目，15 页）、`题目解读.md`、`需要动手的模块.md`、`MiniAgentOS设计文档.md`（v2.0 架构设计）。

## 文档清单

| 文件 | 内容 | 主要读者 |
|---|---|---|
| `docs/01-API-Contract.md` | **接口契约 v1.0（冻结）**：`types.py` 类型、各模块 async 签名、四步执行链路、变更流程 | 全体开发 |
| `docs/02-团队分工.md` | 文件级分工、接口所有权、里程碑 M0-M9、契约测试归属、协作机制 | 全体 |
| `docs/03-配置与目录与状态机.md` | `config.yaml`、目录结构、任务状态机与错误分类 | 全体 |
| `docs/04-数据模型与持久化.md` | SQLite schema、快照增量编码、WAL、启动自恢复 | 陈陆源、林天问 |
| `docs/05-事件与日志schema.md` | 事件信封与类型、面板四视图、指标采集 | 郭启涵、面板开发 |

补充：
- `docs/06-演示-runbook-实验-追溯-答辩.md`：演示脚本、对照实验、需求-模块-代码追溯矩阵、答辩 Q&A。
- `docs/07-进度交接报告.md`：阶段性交接记录；部分内容早于后续代码实现，当前进度以本 README 为准。
- `docs/implementation-plan/plan.md`：AI 辅助编程用的原子任务分解与 REQ 追溯。
- `pptx_dump.txt`：PPT 原文提取（备查）。注意：这是解析出的临时文本，非正式交付物，请勿误当作源材料。

## 建议阅读顺序

1. 先读 `MiniAgentOS设计文档.md` 了解系统全貌；
2. 读 `01-API-Contract.md` 建立接口认识；
3. 按 `02-团队分工.md` 认领自己的文件与契约测试；
4. 按需查阅 `03/04/05/06`；
5. 以本 README 的「当前进度」作为最新状态；`07-进度交接报告.md` 仅作早期实现细节参考。

## 当前进度（2026-12-02）

### 已完成实现

- 工程骨架、配置加载、公共类型、Mock 模型/工具/存储。
- 模型客户端、SQLite 状态与增量快照、工具注册、参数校验、三态权限与审计。
- Runtime 执行循环、步数/超时/错误终止、状态快照、断点恢复及 Confirm 批准/拒绝流程。
- 三层记忆、事件流、IPC 消息总线与共享状态、Timer/Event/Dependency 触发及并发调度。
- Collector → Reader → Writer 论文跟踪 Demo、离线确定性模型、CLI、只读控制台面板和对照实验脚本。

### 验证情况

- 最近一次完整测试：`python -m pytest -q`，**72 passed**。
- 已有 Runtime/IPC/Scheduler 契约测试，以及断点恢复、Confirm 重启恢复和论文跟踪端到端测试。
- 已手动运行离线 Demo；在当前 Windows 通过 `\\wsl.localhost` 访问工作区时，SQLite 文件锁会失败。把数据库放到本机文件系统后可运行，例如：

  ```powershell
  $env:AGENTOS_DB_PATH = "$env:LOCALAPPDATA\MiniAgentOS\agentos.db"
  python -m cli run-demo
  ```

- 面板、守护进程、完整对照实验命令、真实模型接入和打包安装尚未全部单独验证；“代码已存在”不等于这些交付项已经验收。

### 尚需完成

1. 在本机数据库路径下验证 `python -m cli panel`、`status`、`confirm`、`resume` 和 `run-daemon`。
2. 验证并修正 `python -m experiments.run --samples 20 --output experiments/results.csv`，检查实验统计口径和 CSV 输出。
3. 验证 `python -m pip install -e ".[dev]"` 及 `agentos` 控制台入口。
4. 完成真实模型配置验证、README/演示 Runbook 对齐、端到端彩排和最终报告。
5. 复核变更并提交 Git checkpoint；当前代码与新增文件尚未形成提交。
