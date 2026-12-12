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
| `docs/10-最终报告.md` | 汇总系统设计、实现、实验与结论的最终报告 | 全体 |
| `docs/11-答辩分工与提问预案.md` | 答辩讲解分工、每人可能被问的问题与回答口径、现场纪律 | 全体 |
| `docs/ppt/lin-ppt-4-12.md` | PPT-4 执行循环与 PPT-12 真实模型/arXiv 证据素材 | 林天问 |
| `docs/demo/qa-preparation.md` | I-2 答辩 Q&A 预演、答辩原则与 dry-run 清单 | 全体 |

补充：
- `docs/06-演示-runbook-实验-追溯-答辩.md`：演示脚本、对照实验、需求-模块-代码追溯矩阵、答辩 Q&A；含 DeepSeek / arXiv / Web UI / vector 四块新功能演示步骤。
- `docs/07-进度交接报告.md`：阶段性交接记录；部分内容早于后续代码实现，当前进度以本 README 为准。
- `docs/08-AI增强路线分工.md`：AI 增强四块（A 真实模型+arXiv / B vector 记忆 / C Web UI / D CI 收口）的任务边界、接口冻结与验收清单。
- `docs/09-距离完成还差什么.md`：**收尾阶段差距盘点 + 细粒度分工**——分级差距清单、**原子任务分工（每件任务唯一负责人）**、**实验图逐张（FIG-1~7）**、**录屏逐片段（REC-1~9，含成片合成）**、**PPT 逐页（PPT-1~15）**、**报告分章（REP-1~8）**、每人任务清单、依赖排期、验收 Checklist。**收尾阶段先读它**。
- `docs/implementation-plan/plan.md`：AI 辅助编程用的原子任务分解与 REQ 追溯。
- `pptx_dump.txt`：PPT 原文提取（备查）。注意：这是解析出的临时文本，非正式交付物，请勿误当作源材料。

## 建议阅读顺序

1. 先读 `MiniAgentOS设计文档.md` 了解系统全貌；
2. 读 `01-API-Contract.md` 建立接口认识；
3. 按 `02-团队分工.md` 认领自己的文件与契约测试；
4. 按需查阅 `03/04/05/06`；
5. 以本 README 的「当前进度」作为最新状态；`07-进度交接报告.md` 仅作早期实现细节参考。

## 当前进度（2026-12-09）

> 测试基线：`python -m pytest -q` → **124 passed**（Windows 11 / Python 3.12，按 `requirements.lock` 安装）。
> AI 增强四块 A/B/C/D 均已完成，详见 `docs/08-AI增强路线分工.md` §8 验收清单。

### 已完成实现

- 工程骨架、配置加载、公共类型、Mock 模型/工具/存储。
- 模型客户端、SQLite 状态与增量快照、工具注册、参数校验、三态权限与审计。
- Runtime 执行循环、步数/超时/错误终止、状态快照、断点恢复及 Confirm 批准/拒绝流程。
- 三层记忆、事件流、IPC 消息总线与共享状态、Timer/Event/Dependency 触发及并发调度。
- Collector → Reader → Writer 论文跟踪 Demo、离线确定性模型、CLI、只读控制台面板和对照实验脚本。
- **AI 增强四块**：
  - A（真实模型联调 + arXiv 真实数据）：`python -m cli llm-check --tools`；`--source arxiv` 缓存/限速/降级。
  - B（长期记忆向量化）：`memory.persistent_backend ∈ {memory, fulltext, vector, fts}`，真 embedding 语义召回 + 自动降级。
  - C（FastAPI Web UI）：`python -m cli web` 四视图 + 人工确认（approve/reject）。
  - D（工程收口）：`requirements.lock` 全 pin、`.github/workflows/ci.yml`（Win+Linux × 3.11/3.12）、文档/测试数字对齐。

### 验证情况

- 最近一次完整测试：`python -m pytest -q`，**124 passed**（见下“测试分布”）。
- 已有 Runtime/IPC/Scheduler/记忆/权限/搜索稳健化/Web API 契约测试，以及断点恢复、Confirm 重启恢复和论文跟踪端到端测试。
- 已手动运行离线 Demo（`run-demo` exit 0）；Web UI 由 `test_web_api.py` 覆盖四视图与 confirm 交互。
- 若在当前 Windows 通过 `\\wsl.localhost` 访问工作区时 SQLite 文件锁会失败，把数据库放到本机文件系统即可：

  ```powershell
  $env:AGENTOS_DB_PATH = "$env:LOCALAPPDATA\MiniAgentOS\agentos.db"
  python -m cli run-demo
  ```

### 测试分布（124）

| 测试文件 | 通过数 |
|---|---|
| `tests/contract/test_types.py` | 10 |
| `tests/contract/test_model_config.py` | 6 |
| `tests/contract/test_model_config_deepseek.py` | 7 |
| `tests/contract/test_store.py` | 12 |
| `tests/contract/test_tool_runtime.py` | 13 |
| `tests/contract/test_permission.py` | 18 |
| `tests/contract/test_scheduler.py` | 5 |
| `tests/contract/test_ipc.py` | 4 |
| `tests/contract/test_memory.py` | 18 |
| `tests/contract/test_search_robustness.py` | 9 |
| `tests/contract/test_smoke_llm.py` | 6 |
| `tests/contract/test_web_api.py` | 5 |
| `tests/test_runtime_loop.py` | 5 |
| `tests/e2e/test_breakpoint.py` | 4 |
| `tests/e2e/test_paper_tracking.py` | 2 |
| **合计** | **124** |

### 尚需完成

1. 在本机数据库路径下验证 `python -m cli panel`、`status`、`confirm`、`resume` 和 `run-daemon`。
2. 答辩前按 `docs/06` Runbook 做一次现场彩排（DeepSeek / arXiv / Web UI / vector 四块）。
3. 真实调用会联网并产生费用，`submit` / `run-daemon` / `llm-check` 按需执行。
