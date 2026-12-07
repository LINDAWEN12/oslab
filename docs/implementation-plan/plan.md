# Mini AgentOS Implementation Plan

**Date**: 2026-12-02 | **Spec**: `题目解读.md`, `需要动手的模块.md`, `MiniAgentOS设计文档.md`

## Summary

在一个空工程中逐步建立 Python Mini AgentOS，以冻结接口为边界，优先实现可恢复的最小执行循环，再并行接入持久化、工具权限、调度、记忆、IPC、演示与面板。

## Technical Context

- **Language/Version**: Python 3.11+
- **Primary Dependencies**: Pydantic v2, SQLite, asyncio, pytest, PyYAML, OpenAI-compatible HTTP client
- **Storage**: SQLite WAL；增量快照；消息、KV、记忆、审计表
- **Testing**: pytest；MockLLM、MockTool、MockStore；契约测试及断点续跑端到端测试
- **Target Platform**: Windows/WSL/Linux，命令行守护进程
- **Performance Goals**: 默认最多 4 并发；20 步、300 秒兜底；每步持久化
- **Constraints**: 模块间只传 `agentos/types.py` 类型；工具参数只由 Pydantic 校验；完整实现前不能更改冻结契约

## Constitution Check

工作区暂无 `constitution.md`；以下约束采用现有设计文档：

- 冻结接口优先：PASS
- 模块独立、可 mock：PASS
- 每步状态可恢复：PASS
- 权限在工具执行前判定：PASS
- 安全操作须审计：PASS

## Applied Guidelines

- Python：同步代码不得阻塞事件循环，外部查询、文件和网络操作使用 `asyncio.to_thread` 或异步库。
- SQLite：写操作串行并启用 WAL；共享状态更新使用事务。
- 开发方式：契约测试先行，先 Mock 后真实实现。

## Implementation Steps

### Step 1: [Cross-cutting] 工程骨架与公共契约
- **Requirements**: REQ-001, REQ-002, REQ-004
- **Design inputs**: `docs/01-API-Contract.md`, `docs/03-配置与目录与状态机.md`
- **Description**: 建立目录、依赖、公共类型、配置骨架和基础 CLI；修正快照、确认接口歧义后再冻结实现。

### Step 2: [G1] 模型接入与最小 Runtime
- **Requirements**: REQ-001, REQ-003
- **Design inputs**: `docs/01-API-Contract.md` §2、§7
- **Description**: 实现 OpenAI-compatible LLM 调用、重试和最小执行循环。

### Step 3: [G2] SQLite 状态、快照与恢复
- **Requirements**: REQ-004, REQ-012
- **Design inputs**: `docs/04-数据模型与持久化.md`
- **Description**: 实现任务、状态、快照、任务恢复和启动自恢复。

### Step 4: [G3] 工具、校验和权限
- **Requirements**: REQ-002, REQ-008, REQ-009
- **Design inputs**: `docs/01-API-Contract.md` §3、§6
- **Description**: 实现注册表、工具 schema、四步执行链路、三态权限及审计。

### Step 5: [G4] 调度与多 Agent 通信
- **Requirements**: REQ-006, REQ-007
- **Design inputs**: `docs/01-API-Contract.md` §8、§9
- **Description**: 实现任务队列、定时/事件/依赖触发、并发分发和语义消息。

### Step 6: [G5] 三层记忆
- **Requirements**: REQ-005
- **Design inputs**: `docs/01-API-Contract.md` §5
- **Description**: 实现工作、会话和持久记忆的组装、检索与裁剪。

### Step 7: [G6] 论文跟踪应用与演示入口
- **Requirements**: REQ-010
- **Design inputs**: `MiniAgentOS设计文档.md` §4、`docs/06-演示-runbook-实验-追溯-答辩.md`
- **Description**: 实现 Collector/Reader/Writer、真实或 Mock 数据工具和 CLI。

### Step 8: [Cross-cutting] 可观测性、面板、实验与文档
- **Requirements**: REQ-011
- **Design inputs**: `docs/05-事件与日志schema.md`
- **Description**: 实现事件流、只读面板、对照实验、追溯和最终交付文档。

## Project Structure

```text
agentos/
  types.py model_config.py capability.py store.py runtime.py
  scheduler.py memory.py tool_runtime.py permission.py ipc.py events.py
  tools/
app/
cli/
panel/
tests/
  contract/
  e2e/
  mocks/
experiments/
workspace/
docs/
config.yaml
.env.example
```

## Testing Strategy

- **appType**: Messaging + CLI + SQLite-backed local application
- **Critical journeys**:
  1. 提交任务并跑完 Runtime 最小循环。
  2. 执行中断后恢复到下一步并得到一致结果。
  3. 非法参数、DENY 和 CONFIRM 的副作用隔离。
  4. 定时/依赖任务正确激活且并发度受限。
  5. 论文跟踪演示生成报告并写入工作目录。
- **Primary stack**: pytest + asyncio；SQLite；MockLLM/MockTool；可选 arXiv HTTP。
- **Fallback**: 无 Docker 时使用 SQLite 和文件 fixtures，不使用外部数据库。
- **Acceptance**: 所有契约测试通过；断点恢复一致性测试通过；演示可一键复现。

## Atomic Tasks

### Phase 1: 工程初始化

- [ ] T001 [Cross-cutting] [Plan:1.1] 创建 `agentos/`、`app/`、`cli/`、`panel/`、`tests/{contract,e2e,mocks}/`、`workspace/`、`experiments/` 目录结构。
- [ ] T002 [Cross-cutting] [P] [Plan:1.1] 创建 `pyproject.toml`，固定 Python 3.11+、pytest、pytest-asyncio、Pydantic v2 和 SQLite 无额外依赖约束。
- [ ] T003 [Cross-cutting] [P] [Plan:1.1] 创建根目录 `.gitignore`，排除 `.env`、`data/`、`workspace/`、`*.db`、`*.db-wal`、缓存和虚拟环境。
- [ ] T004 [Cross-cutting] [P] [Plan:1.1] 创建 `config.yaml` 和 `.env.example`，不提交真实密钥。
- [ ] T005 [Cross-cutting] [Plan:1.1] 在 `docs/01-API-Contract.md` 补齐 v1.0 日期，并明确 CONFIRM 持久化字段和恢复唤醒接口。
- [ ] T006 [Cross-cutting] [Plan:1.1] 在 `docs/05-事件与日志schema.md` 增加 `snapshot.restored` 的正式负载和产生点。

### Phase 2: 公共契约和模拟依赖

- [ ] T007 [G1] [Plan:1.1,2.1] 在 `agentos/types.py` 实现契约中的枚举、数据类、Protocol 和公共类型。
- [ ] T008 [G1] [P] [Plan:1.1] 在 `tests/contract/test_types.py` 测试所有公共类型可构造、枚举值稳定。
- [ ] T009 [G1] [P] [Plan:1.1] 在 `tests/mocks/mock_llm.py` 实现可预设响应的 MockLLM。
- [ ] T010 [G1] [P] [Plan:1.1] 在 `tests/mocks/mock_store.py` 实现内存版 StateStore mock。
- [ ] T011 [G1] [P] [Plan:1.1] 在 `tests/mocks/mock_tool.py` 实现可记录参数和副作用的 MockTool。

### Phase 3: 模型接入与最小 Runtime

- [ ] T012 [G1] [Plan:2.1] 在 `agentos/model_config.py` 实现 `ModelConfig` 和 OpenAI-compatible `LLMClient.chat()`。
- [ ] T013 [G1] [Plan:2.1] 为模型异常、重试、退避和 FinishReason.ERROR 实现转换逻辑。
- [ ] T014 [G1] [P] [Plan:2.1] 在 `tests/contract/test_model_config.py` 验证 mock 返回结构、无异常和重试契约。
- [ ] T015 [G1] [Plan:2.1,2.2] 在 `agentos/runtime.py` 实现状态恢复、四步循环、保存和终止判断骨架。
- [ ] T016 [G1] [Plan:2.2] 实现 Runtime 的 Goal Done、Max Steps、Timeout 和 Error 四种结果。
- [ ] T017 [G1] [Plan:2.2] 在 `tests/test_runtime_loop.py` 验证模型只回答和工具调用两条最小循环。

### Phase 4: SQLite 状态存储与恢复

- [ ] T018 [G2] [Plan:3.1] 在 `agentos/store.py` 创建 SQLite 连接、WAL、表结构和同步写锁。
- [ ] T019 [G2] [Plan:3.1] 实现 `save/load/set_status` 和任务表操作。
- [ ] T020 [G2] [Plan:3.1] 实现 `checkpoint/restore/history`，明确最近快照和指定步快照语义。
- [ ] T021 [G2] [Plan:3.1] 实现增量快照 diff 计算、保存和按基线回放恢复。
- [ ] T022 [G2] [P] [Plan:3.1] 在 `tests/contract/test_store.py` 验证保存恢复、快照单调性和指定步恢复。
- [ ] T023 [G2] [Plan:3.1] 在 `agentos/store.py` 实现任务队列 `enqueue/pending_tasks/mark_done`。
- [ ] T024 [G2] [Plan:3.1] 实现 `kv_get/kv_set/kv_update` 原子事务和共享锁。
- [ ] T025 [G2] [Plan:3.2] 实现启动自恢复扫描，恢复 running 任务并处理 waiting_confirm。
- [ ] T026 [G2] [Plan:3.2] 在 `tests/e2e/test_breakpoint.py` 验证恢复结果与不中断执行一致。

### Phase 5: 工具注册、校验和权限（M3，交互接口 + 安全控制）

- [x] T027 [G3] [Plan:4.1] 在 `agentos/capability.py` 实现 Tool 协议、重复注册保护和 OpenAI schema 导出。
- [x] T028 [G3] [P] [Plan:4.1] 在 `tests/contract/test_tool_runtime.py` 建立未知工具、非法参数和多 call 短路测试。
- [x] T029 [G3] [Plan:4.1] 在 `agentos/tool_runtime.py` 实现按顺序执行的参数校验→权限→调用四步链路。
- [x] T030 [G3] [Plan:4.1] 在 `agentos/permission.py` 实现 Allow/Confirm/Deny 判定及工作目录和域名规则。
- [x] T031 [G3] [P] [Plan:4.1] 在 `tests/contract/test_permission.py` 验证三态决策和审计日志。
- [x] T032 [G3] [Plan:4.1] 实现 `read_file`、`write_file`、`search_mock`、`send_email` 内置工具及其 Pydantic 参数模型。
- [x] T033 [G3] [Plan:4.1] 实现 CONFIRM 挂起、人工确认恢复和拒绝终态接口。

> M3 验收（`docs/02`）：非法参数 / 越权 / 挂起测试通过。对应用例见
> `tests/contract/test_tool_runtime.py`、`tests/contract/test_permission.py`、
> `tests/e2e/test_breakpoint.py`（approve 幂等 + reject 终态 + approved_args 覆盖）。

### Phase 6: 调度、IPC 和记忆

- [ ] T034 [G4] [Plan:5.1] 在 `agentos/scheduler.py` 实现 submit、队列、Semaphore 并发分发和任务完成回调。
- [ ] T035 [G4] [P] [Plan:5.1] 实现 Timer、Event 和 Dependency Trigger。
- [ ] T036 [G4] [P] [Plan:5.1] 在 `tests/contract/test_scheduler.py` 验证依赖拓扑、并发上限和触发激活。
- [ ] T037 [G4] [Plan:5.1] 在 `agentos/ipc.py` 实现持久化、有界队列的 MessageBus 和 SharedState。
- [ ] T038 [G4] [P] [Plan:5.1] 在 `tests/contract/test_ipc.py` 验证不丢不乱序和并发原子更新。
- [ ] T039 [G5] [Plan:6.1] 在 `agentos/memory.py` 实现 Working、Session 和 FullText/Persistent 三层记忆。
- [ ] T040 [G5] [Plan:6.1] 在 `agentos/memory.py` 实现上下文裁剪、检索注入和已处理项去重。
- [ ] T041 [G5] [P] [Plan:6.1] 在 `tests/contract/test_memory.py` 验证 system 首条、最新观测末条和 token 上限。

### Phase 7: 论文跟踪演示与 CLI

- [ ] T042 [G6] [Plan:7.1] 在 `app/` 实现 Collector、Reader、Writer 三个任务工厂和依赖链。
- [ ] T043 [G6] [Plan:7.1] 实现论文 Mock 数据源、共享论文池和每日简报工具。
- [ ] T044 [G6] [Plan:7.1] 在 `cli/` 实现 `submit/status/resume/run-daemon/confirm` 命令入口。
- [ ] T045 [G6] [Plan:7.1] 集成 Runtime、Scheduler、Memory、Tool、Permission、IPC 和 StateStore。
- [ ] T046 [G6] [Plan:7.1] 在 `tests/e2e/` 编写论文跟踪端到端和确认挂起恢复测试。

### Phase 8: 可观测性、面板和交付

- [ ] T047 [Cross-cutting] [Plan:8.1] 在 `agentos/events.py` 实现统一 Event、有界队列和 JSONL/SQLite 可选持久化。
- [ ] T048 [Cross-cutting] [Plan:8.1] 在 `panel/` 实现任务队列、执行轨迹、权限决策和快照只读四视图。
- [ ] T049 [Cross-cutting] [Plan:8.1] 创建 `experiments/baseline.py` 和本系统运行脚本，固定同一测试任务集。
- [ ] T050 [Cross-cutting] [Plan:8.1] 输出 `experiments/results.csv` 和成功率、工具成功率、步数、token、恢复正确率报告。
- [ ] T051 [Cross-cutting] [Plan:8.1] 完善演示 Runbook、需求追溯矩阵、答辩 Q&A 和项目 README。
- [ ] T052 [Cross-cutting] [Plan:8.1] 运行完整测试并修正跨模块集成失败，保留可复现的演示证据。

## Requirement Mapping

| REQ ID | Description | Plan Items | Implementation Evidence |
|---|---|---|---|
| REQ-001 | 可配置并切换 OpenAI-compatible 模型 | 2.1 | `agentos/model_config.py`, `tests/contract/test_model_config.py` |
| REQ-002 | 标准化能力接入和工具 schema | 1.1, 4.1 | `agentos/capability.py`, `agentos/tools/*` |
| REQ-003 | Runtime 四步循环和四种终止 | 2.1, 2.2 | `agentos/runtime.py`, `tests/test_runtime_loop.py` |
| REQ-004 | SQLite 状态持久化与快照 | 1.1, 3.1 | `agentos/store.py`, `tests/contract/test_store.py` |
| REQ-005 | 工作/会话/持久三层记忆 | 6.1 | `agentos/memory.py`, `tests/contract/test_memory.py` |
| REQ-006 | 三类触发、队列和并发调度 | 5.1 | `agentos/scheduler.py`, `tests/contract/test_scheduler.py` |
| REQ-007 | 消息总线和共享状态 | 5.1 | `agentos/ipc.py`, `tests/contract/test_ipc.py` |
| REQ-008 | 工具参数校验和标准化结果 | 4.1 | `agentos/tool_runtime.py`, `tests/contract/test_tool_runtime.py` |
| REQ-009 | Allow/Confirm/Deny 行为权限 | 4.1 | `agentos/permission.py`, `tests/contract/test_permission.py` |
| REQ-010 | 论文跟踪端到端演示 | 7.1 | `app/`, `cli/`, `tests/e2e/` |
| REQ-011 | 结构化事件、面板和对照实验 | 8.1 | `agentos/events.py`, `panel/`, `experiments/` |
| REQ-012 | 崩溃恢复和断点续跑 | 3.1, 3.2 | `agentos/store.py`, `tests/e2e/test_breakpoint.py` |
