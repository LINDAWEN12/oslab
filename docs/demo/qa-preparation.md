# Mini AgentOS — 答辩 Q&A 预演稿（I-2，负责人：林）

> 用途：答辩前 20 分钟 dry-run 的**提问清单 + 标准回答口径**。基于 `docs/06` §4 扩展，补充验收/数据/合规类追问。
> 使用方式：一人扮老师随机抽问，答辩人按"**一句话结论 → 证据/代码 → 一句兜底**"三段式回答；
> 每题标注 **[证据]** 指向可当场打开的文件/命令，杜绝"口说无凭"。

---

## 0. 答辩节奏与三条铁律

| 阶段 | 时长 | 要点 |
|---|---|---|
| 开场 + 架构 | 3 min | 一句话定位："给 Agent 补一层 OS 内核"；九模块映射表（PPT-3） |
| 机制串讲 | 6 min | 四步循环（PPT-4）→ 断点续跑（PPT-5）→ 权限/工具（PPT-9/10）→ 记忆 → 调度 → IPC |
| 演示 | 5 min | 照 `docs/demo/one-page-script.md` 走；网络异常直接播 `demo.mp4` |
| 真实证据 | 2 min | PPT-12：`llm-check` 三 PASS + arXiv 5 样本 + 真实端到端任务 |
| Q&A | 剩余 | 本稿 |

**三条铁律**：① 先给结论再给证据；② 不确定就打开代码/日志，不猜数字；③ 数字口径统一 — **124 passed / 恢复正确率 100%（20/20、5/5）/ 平均 2.67 步 / 74.67 tokens**。

---

## 1. 定位与对比类

### Q1.1 你们和 AIOS / LangChain / AutoGen 这类框架的区别是什么？
- **结论**：它们是"造 Agent 的框架"，我们是"跑 Agent 的内核"——回答的是"谁来调度、状态存哪、能做什么、何时运行"。
- **证据**：`docs/report/web-permission-report-2-3.3-3.4.md` §2.3 九模块与 OS 概念映射表；对照实验用的是"无统一调度/无快照/无校验"的直连基线（`experiments/run.py`）。
- **兜底**：借鉴 AIOS 的模块划分（scheduler/memory/tool），但简化持久化与多租户，用 SQLite 增量快照替代分布式存储，强调课程级最小闭环。

### Q1.2 这些 OS 概念只是"贴标签"吗？有没有真正落地？
- **结论**：每条映射都有独立模块 + 契约测试，且相互作用（如"每步落盘"直接产生断点续跑能力）。
- **证据**：`pytest -q` → 124 passed；`tests/contract/` 下 11 个契约文件对应各模块；`docs/README.md` 测试分布表。

### Q1.3 为什么是"9 个模块"？少一个会怎样？
- **结论**：9 个模块构成一条闭环依赖链，缺任一都会破坏"稳定/安全/持续"之一；`EventBus` 横切但不在编号内。
- **证据**：`docs/report/web-permission-report-2-3.3-3.4.md` §2.3 表（模块-文件-职责一一可查）。

---

## 2. 执行管理与断点续跑类

### Q2.1 断点续跑怎么保证正确？
- **结论**：每步落"基线全量 + 增量 diff"快照，恢复时按步回放；e2e 断言"恢复产物 == 不中断产物"。
- **证据**：`agentos/store.py::checkpoint/restore`、`agentos/storage/snapshot.py`；`tests/e2e/test_breakpoint.py`；FIG-4 恢复正确率 100%。
- **追问 → 怎么证明"字节级一致"**：e2e 比对最终 Markdown 文件内容；`task.started(restored=true, from_step=1)` 事件可查。
- **兜底**：演示现场用 `scripts/demo_breakpoint.py --phase crash` → `--phase resume`，kill 进程后新进程续跑。

### Q2.2 增量快照会不会丢字段？重复 checkpoint 同一步怎么办？
- **结论**：diff 基线只取 `<= step-1` 的快照，避免同 step 二次 checkpoint 把残缺增量当基线。
- **证据**：`agentos/store.py::checkpoint` 注释与 `_flat_at(upto=step-1)`；该边界有契约测试固定。
- **追问 → 为什么快照不存全量**：对话历史使状态体积随步数线性增长，全量快照写放大严重；增量只存变化，空间与写放大显著更低。

### Q2.3 Confirm 挂起后进程崩了怎么办？重复批准会不会重复执行？
- **结论**：`pending_confirm` 落库、状态 `WAITING_CONFIRM`，重启后 `recoverable_tasks()` 扫回；approve 只执行一次，重复批准因任务终态直接返回（幂等）。
- **证据**：`agentos/runtime.py::resume`；`tests/e2e/test_breakpoint.py` 的 approve 幂等 / reject 终态用例。
- **兜底**：`error=confirm_rejected` 时工具零执行、副作用为 0，审计里能查到 reject 记录。

### Q2.4 超时和步数上限是怎么实现的？会不会卡死？
- **结论**：模型调用与工具执行都 `asyncio.wait_for(剩余超时)`；每轮开头查 `step>=max_steps`、剩余时间 `<=0`，四种终止都写明确终态与 error。
- **证据**：`agentos/runtime.py::_run_loop` / `_remaining`；`tests/test_runtime_loop.py` 5 项。
- **追问 → 网络卡住怎么办**：单次调用按剩余超时截断，不会无限等；模型异常被归一为 `finish_reason=ERROR`，不向循环抛异常。

### Q2.5 单步内多个 tool_call，中途失败会怎样？副作用会不会半完成？
- **结论**：按序执行、遇 `pending` 短路；单步内不提供更细回滚点——这是已知局限，靠工具自身幂等兜底（`append(unique_key=...)` 去重）。
- **证据**：`tests/contract/test_tool_runtime.py` 多 call 短路用例；报告 §3.2.7 局限。

---

## 3. 权限与工具类

### Q3.1 权限为什么不能只在工具里 if 判断？
- **结论**：权限是行为级、需集中审计、需与工具解耦才能统一策略（路径/域名/工具名白名单）并留痕。
- **证据**：`agentos/permission.py` 判定流水线（先禁止→再确认→后白名单）；`docs/report/web-permission-report-2-3.3-3.4.md` §3.3.2 表。
- **追问 → 工具自述 allow 会不会绕过 deny**：不会，策略文件优先级高于工具自述（`deny_actions` 最先判）。

### Q3.2 怎么防路径穿越（`date="../../evil"`）？
- **结论**：两层防护——`WriteBriefArgs.date` 正则 `^\d{4}-\d{2}-\d{2}$`；权限层按**实际落盘路径** `Path.resolve()` 后做前缀判定。
- **证据**：`agentos/permission.py::_path_target/is_within`；`test_tool_runtime.py` 的 `write_brief` 穿越用例。
- **兜底**：符号链接/`..` 都被解析到真实位置，工作目录外无法通过前缀伪造。

### Q3.3 域名白名单能防伪装吗？`evilarxiv.org` 会放行吗？
- **结论**：不匹配——只允许精确域名与真子域（`sub.export.arxiv.org`），后缀伪装不以 `.arxiv.org` 结尾即拒。
- **证据**：`tests/contract/test_permission.py` 域名子域与伪装用例（共 18 项）。

### Q3.4 参数校验和模型看到的 schema 会不会漂移？
- **结论**：同一 `args_model`（Pydantic）既导出 OpenAI function schema 又用于运行时校验，**单一来源**。
- **证据**：`agentos/capability.py::openai_schemas`、`agentos/tool_runtime.py` ② 步 `model_validate_json`。

### Q3.5 非法参数会不会已经产生副作用？
- **结论**：不会——"先校验、再判权、最后执行"，参数不合法直接 `invalid_args`，既不进权限判定也不触达工具。
- **证据**：`test_tool_runtime.py` 非法参数零副作用用例；REC-5 操作卡。

---

## 4. 记忆、调度与 IPC

### Q4.1 为什么默认全文记忆不用向量？
- **结论**：默认 `fulltext` 零依赖、离线可控；长期记忆后端已抽象 `PersistentBackend`，一行配置切 `vector`（真 embedding，384 维多语）或 `fts`（SQLite FTS5），缺模型/断网自动降级。
- **证据**：`scripts/smoke_memory_vector.py` 6/6 PASS；`tests/contract/test_memory.py` 确定性 embedder 覆盖降级。
- **追问 → 降级会不会崩**：降级只置 `is_degraded=True`，不回抛异常，绝不拖垮调度。

### Q4.2 上下文怎么防 token 溢出？
- **结论**：`build_context` 用 `deque(maxlen=working_window)` + 中英文 token 估算，超 `token_budget`（默认 6000）优先裁较早工作记忆；强制 `messages[0]` 为系统提示、末条为最新观测。
- **证据**：`agentos/memory.py`；`test_memory.py`。

### Q4.3 三种触发器分别解决什么问题？依赖触发会不会轮询空转？
- **结论**：Timer（cron 五段解析）、Event（订阅总线 topic）、Dependency（前序 DONE 才激活）；依赖触发用 `asyncio.Event` 回调通知而非轮询，空转零开销。
- **证据**：`agentos/scheduler.py`；`tests/contract/test_scheduler.py` 5 项。

### Q4.4 并发上限怎么定？任务洪峰会怎样？
- **结论**：`asyncio.Semaphore(max_concurrency=4)` 类比核数，防耗尽模型配额；任务入队即落 SQLite，重启不丢。
- **追问 → 角色路由**：按 `agent_profile` 优先分发同角色 Runtime，无匹配轮转兜底。

### Q4.5 共享状态并发写有竞态吗？消息总线丢消息吗？
- **结论**：`SharedState` 基于 `kv_update` 的 `BEGIN IMMEDIATE` 原子读-改-写；总线每订阅者有界队列（128）背压 + `bus:<topic>` 持久化保序。
- **证据**：`agentos/ipc.py`；`tests/contract/test_ipc.py` 4 项（不丢不乱序/并发无竞态/背压/持久化回放）。
- **追问 → 总线接到演示链路了吗**：还没有（已知局限 §6.2），演示走共享状态，计划加 `papers.new` 事件形成双通道。

---

## 5. 实验与数据类（最容易被追问）

### Q5.1 成功率和基线都是 100%，说明内核没用？
- **结论**：成功率持平是**基线选得公平**（单步任务本就容易成），内核价值在"同等成功率下多了恢复/安全/协作"；核心差异看 FIG-4。
- **证据**：FIG-4 恢复正确率 AgentOS 100% vs 基线 N/A；FIG-3 开销 2.67 步 / 74.67 tokens 是"为换来这些能力的可控代价"。

### Q5.2 恢复正确率 100% 是怎么测的？会不会是自己造的数据？
- **结论**：在 Reader 第 1 步落盘后强制 kill 进程，全新 Runtime 恢复，比对最终产物字节级一致；Mock 20/20 + 真实 arXiv 5/5。
- **证据**：`experiments/run.py::_metrics` 的 `recovery_correctness`；`docs/evidence/arxiv-run.log`；FIG-4。

### Q5.3 样本只有 20 / 5，太少了吧？
- **结论**：Mock 20 是离线确定性规模化验证；arXiv 5 是真实数据受接口限速（≥3s）权衡；两组步数/token 一致正说明结论稳定。
- **兜底**：如实说明是小规模课程实验，指标趋势清晰、口径统一（基线恢复记 N/A 已注明）。

### Q5.4 基线为什么恢复正确率是 N/A 而不是 0？
- **结论**：基线无快照机制，"恢复能力"不适用，N/A；等效视为 0%（中断即丢失、只能重跑）。

### Q5.5 基线 token 是 0，公平吗？
- **结论**：基线是硬编码直连脚本（无 LLM 决策），token 自然为 0；我们比较的是"有无智能决策+内核"的端到端效果，已在报告中说明口径。

### Q5.6 真实模型/arXiv 是真是假？
- **结论**：真——`llm-check` 三项 PASS（含 `tool_calls` 解析），真实端到端任务 6 步 / 40,385 tokens 产出当日 cs.CR 简报（真实 arXiv 摘要、权限审计全 allow）。
- **证据**：`docs/evidence/llm-check.log/.png`、`arxiv-run.log/.png`、`real-submit.md`、`real-report-2026-12-10.md`、`web-real-task.png`。
- **追问 → 现场断网**：arXiv 有缓存、失败降级 mock；LLM 断网可 `--offline`；`demo.mp4` 兜底。

---

## 6. 工程与合规类

### Q6.1 你们怎么保证复现？换台机器能跑吗？
- **结论**：`requirements.lock` 全 pin，干净克隆 → 锁文件安装 → `pytest -q` = 124；CI 覆盖 Ubuntu+Windows × Python 3.11/3.12。
- **证据**：`.github/workflows/ci.yml`、`requirements.lock`；`docs/README.md` 测试分布。

### Q6.2 API Key 会不会泄露进仓库？
- **结论**：`.env` 在 `.gitignore`，`.env.example` 仅模板；`llm-check` 全程脱敏 key、失败 `exit 1` 不抛栈；证据截图 key 已脱敏。
- **证据**：`docs/evidence/README.md` 备注；`scripts/smoke_llm.py`。

### Q6.3 生产可用吗？有哪些局限？
- **结论**：课程级 Mini 内核，明确局限：单机单进程、总线未接主链路、静态权限、启发式 token 估算、快照无清理策略。
- **证据**：`docs/report/guo-report-3.6-3.7-5-6.md` §6；报告 §7.3。
- **兜底**：相关接口（触发器/记忆后端/权限引擎/IPC）均抽象冻结，可增量改进不破坏 124 项测试。

### Q6.4 演示现场要是出故障？
- **结论**：三步兜底——`run-demo` 离线确定性（无网无 Key）；`demo.mp4` 录屏成片；证据日志与截图可静态展示。
- **证据**：`docs/demo/one-page-script.md`、`docs/demo/demo.mp4`、`docs/evidence/`。

---

## 7. 分工与"谁做了什么"（问组员时）

| 成员 | 承担模块 | 可现场打开的产物 |
|---|---|---|
| 林天问 | 执行管理（Runtime）、模型接入、Git 收口、真机联调、统稿 | `agentos/runtime.py`、`docs/evidence/*`、`slip-report §1/§3.1-3.2/§7`、PPT-4/12 |
| 郭启涵 | 调度、协作通信（IPC）、录屏成片、PPT 串联、演示脚本 | `agentos/scheduler.py`、`agentos/ipc.py`、`demo.mp4`、PPT-1/2/7/8/14/15 |
| 戴安信 | 工具运行时、权限、Web UI、架构图 | `agentos/tool_runtime.py`、`agentos/permission.py`、`panel/`、PPT-3/9/10/11 |
| 陈陆源 | 状态存储、记忆、实验数据与图 | `agentos/store.py`、`agentos/memory*.py`、`experiments/`、PPT-5/6/13 |

> 注：上表 `slip-report` 为笔误占位说明——指 `docs/report/lin-report-1-3.1-3.2-7.md`。

---

## 8. Dry-run 执行清单（20 分钟）

1. [ ] 环境：`python -m pytest -q` 先跑一遍确认 124（30s）。
2. [ ] 按 `docs/demo/one-page-script.md` 走演示一遍，计时。
3. [ ] 抽本稿 8–10 题串问，重点压 Q5 类数据追问与 Q2.1/Q2.2 快照细节。
4. [ ] 打开 `docs/evidence/` 四类证据各一次，确认截图可读、路径正确。
5. [ ] 确认 `demo.mp4`、PPT、报告 PDF 均可打开。
6. [ ] 记录暴露的问题 → 会前修复或补口径。
