# Mini AgentOS 最终报告分章稿（陈：§3.5 记忆机制 & §4 实验方法与数据）

> 说明：本稿供**林**统稿合入 `docs/10-最终报告.md`。图表引用路径均为相对 `docs/` 目录（当前位于 `docs/report/` 故写为 `../figures/fig*.png` 便于 GitHub 预览；合入 `docs/10-最终报告.md` 时去掉 `../` 即可）。

---

## 3.5 记忆机制

传统大模型对话应用通常直接将全部历史消息拼接进提示词，面对长流程或多智能体持续运行场景时，极易引发上下文窗口溢出、历史经验无法跨任务复用以及重复处理同一信息等问题。借鉴操作系统分级存储（寄存器/缓存/主存/外存）思想，Mini AgentOS 在 `agentos/memory.py` 与 `agentos/memory_backends.py` 中设计并实现了**三层记忆架构**与**可插拔长期记忆后端**。

### 3.5.1 三层记忆模型与上下文组装

1. **工作记忆（Working Memory）**
   - 以固定容量双端队列 `deque(maxlen=working_window)`（默认 `8`）维护当前任务最近的交互片段。
   - 在每次执行循环的 `Build` 阶段，`Memory.build_context(state)` 负责组装发送给模型的上下文，并强制满足三项契约不变式：
     1. `messages[0]` 恒为系统提示词（`system_prompt`）；
     2. 末条消息恒为当前最新观测或用户目标；
     3. 通过中英文混合估算器 `estimate_tokens()` 控制总 Token 数不超过 `token_budget`（默认 `6000`），超限时优先裁剪较早的工作记忆条目，避免上下文溢出导致模型调用失败。
2. **会话记忆（Session Memory）**
   - 由 `SessionStore` 管理，记录单任务全生命周期轨迹，并通过 `StateStore.memory_add` / `memory_list` 持久化至 SQLite `memory` 表，按时间戳有序回放，支持运行审计与问题排查。
3. **长期记忆（Persistent Memory）**
   - 跨任务、跨会话保存沉淀知识（如已处理论文记录、用户偏好与历史摘要）。
   - 支持按 `meta.unique_key` 执行幂等去重，防止定时任务在多日调度中对同一篇论文重复摘要。
   - 在 `build_context` 中根据当前任务目标与最新观测异步检索 `top_k` 条相关记忆并注入上下文，检索操作通过 `asyncio.to_thread` 卸载到线程池，确保不阻塞异步调度事件循环。

### 3.5.2 四种可插拔长期记忆后端与自动降级

为兼顾“零外部依赖可控复现”与“真实语义检索能力”，长期记忆层抽象了统一的 `PersistentBackend` 协议（`add` / `search` / `__len__` / `clear` / `is_degraded`），支持通过 `config.yaml` 中 `memory.persistent_backend` 一行切换四种实现：

| 后端名称 | 实现类 | 检索机制 | 持久化与依赖特征 | 典型适用场景 |
|---|---|---|---|---|
| `fulltext` / `memory`（默认） | `MemoryBackend` | 词项倒排 + bigram 子词打分 | 零外部依赖，支持可选落 SQLite | 默认离线运行、CI 与可控评审 |
| `vector` | `VectorBackend` | 余弦相似度语义检索（默认 `paraphrase-multilingual-MiniLM-L12-v2`，384 维） | 依赖 `sentence-transformers`；重启时可从 `StateStore` 恢复编码 | 中英混写近义查询、语义召回 |
| `fts` | `FTSBackend` | SQLite FTS5（`trigram` 分词） | 独立 SQLite 文件持久化，重启免重建索引 | 大规模中文短子串快速检索 |

为保证内核高可用，`VectorBackend` 与 `FTSBackend` 均内置**优雅降级（Graceful Degradation）**机制：当运行环境缺少 `sentence-transformers`、处于断网离线且无本地模型缓存、或推理期间发生异常时，后端自动切换至 `MemoryBackend` 全文兜底并置位 `is_degraded = True`，绝不向调度器抛出未捕获异常。

在真模型联调脚本 `scripts/smoke_memory_vector.py` 中，对多语向量模型执行了 6 项端到端验证（模型加载 384 维探针、中英混写提示注入语义召回、邮件语义召回、空查询返回空列表、SQLite 跨重启恢复召回、注入异常触发平滑降级），全部取得 **6/6 PASS**；同时在无模型环境下，`tests/contract/test_memory.py` 使用确定性 embedder 覆盖了后端切换、去重、重启恢复与降级全部契约路径。

---

## 4. 实验方法与数据分析

### 4.1 实验设计与对照口径

为客观评估 Mini AgentOS 内核在真实任务闭环中的有效性与开销，本实验采用“每日网络安全（`cs.CR`）论文跟踪与简报生成”作为统一基准任务，构造以下两组对照系统（源码见 `experiments/run.py` 与 `experiments/baseline.py`）：

- **Mini AgentOS（实验组）**：完整启用内核的 `Scheduler`、`AgentRuntime`、`StateStore`（SQLite 增量快照）、`ToolRuntime`（Schema 参数校验 + 权限三态门控）、`SharedState` 与 `Memory`，由 `Collector → Reader → Writer` 三个协作 Agent 依序完成论文抓取、筛选摘要与 Markdown 日报生成。
- **Direct baseline（基线组）**：无统一调度、无增量快照、无参数校验与权限控制的最小直连脚本，单步抓取论文并直接拼接写入文件。

实验覆盖两组数据源，所有结果均可由 `python -m experiments.run` 与 `python -m experiments.plot` 一键复现：
1. **Mock 离线数据集（`n = 20`）**：20 个连续日期的完整论文跟踪流水线，完全离线、确定性可复现，结果输出至 `experiments/results.csv`。
2. **arXiv 真实数据源（`n = 5`）**：通过 `SearchArxivTool` 访问 `export.arxiv.org` 真实抓取 `cs.CR` 最新论文，配合 ≥3 秒请求限速、本地磁盘缓存（`experiments/arxiv-cache/`）与断网 Mock 降级策略，实现“真实数据、首次抓取后离线可复算”，结果输出至 `experiments/results-arxiv.csv`。

实验共采集 **5 项核心指标**，避免仅依赖二元成功率掩盖效率与可靠性差异：
1. **任务成功率（`task_success_rate`）**：三阶段流水线全部达到 `DONE` 的任务占比。
2. **工具调用成功率（`tool_call_success_rate`）**：事件流中 `tool.result(ok=true)` 占 `tool.call` 总数的比例。
3. **平均步数（`average_steps`）**：每任务完成所需执行循环步数的均值。
4. **平均 Token 开销（`average_tokens_per_success`）**：每成功任务消耗的模型总 Token 均值。
5. **断点续跑恢复正确率（`recovery_correctness`）**：对全部 `n` 个样本模拟进程中途崩溃（在 `Reader` 完成第 1 步落盘 SQLite 快照后强制中断，关闭数据库并在全新 `AgentRuntime` 实例中恢复，触发 `task.started(restored=true, from_step=1)`），统计恢复后最终任务状态、摘要输出与生成的 Markdown 日报文件均与不中断运行完全一致的比例。由于 `Direct baseline` 为无状态单次脚本、不具备快照与断点恢复机制，其该项指标记为 `N/A`（等效恢复能力 `0%`）。

### 4.2 实验结果汇总

表 4-1 汇总了 Mock（`n = 20`）与 arXiv（`n = 5`）两组对照实验的实测数据：

| 数据源与样本数 | 系统 | 任务成功率 | 工具调用成功率 | 平均步数 | 每成功任务平均 Token | 断点续跑恢复正确率 |
|---|---|---:|---:|---:|---:|---:|
| Mock（`n=20`） | **Mini AgentOS** | **100.0%** | **100.0%** | **2.67** | **74.67** | **100.0%（20/20）** |
| Mock（`n=20`） | Direct baseline | 100.0% | 100.0% | 1.00 | 0.00 | N/A（无快照机制） |
| arXiv（`n=5`） | **Mini AgentOS** | **100.0%** | **100.0%** | **2.67** | **74.67** | **100.0%（5/5）** |
| arXiv（`n=5`） | Direct baseline | 100.0% | 100.0% | 1.00 | 0.00 | N/A（无快照机制） |

*(注：在 arXiv 模式下，论文数据来自真实 `export.arxiv.org` 接口并落盘至 `experiments/arxiv-cache/`；决策模型保持使用确定性 `PaperDemoModel` 以保证实验可控、可复算，因此两组数据源的步数与 Token 均值一致；断网环境下重跑 `--source arxiv` 命中缓存且退出码为 0。)*

### 4.3 可视化分析

#### （1）任务成功率与工具调用成功率（FIG-1、FIG-2）

![FIG-1 任务成功率对比](../figures/fig1-success.png)

![FIG-2 工具调用成功率对比](../figures/fig2-tool.png)

如图 FIG-1 与 FIG-2 所示，在 20 组 Mock 任务与 5 组真实 arXiv 任务中，Mini AgentOS 的任务成功率与工具调用成功率均达到 **100.0%**，与轻量直连基线持平。需要强调的是，Mini AgentOS 的每一次工具调用均额外经过了 `ToolRuntime` 的 Pydantic Schema 参数校验、权限引擎三态（`allow / confirm / deny`）判定以及结构化审计落盘，且三阶段多 Agent 通过 `SharedState` 与依赖调度完成接力；在增加完整安全与协作机制的前提下，并未引入额外失败率。

#### （2）执行步数与 Token 开销分析（FIG-3）

![FIG-3 执行开销对比：平均步数与 Token](../figures/fig3-steps-token.png)

如图 FIG-3 所示，Mini AgentOS 的单任务平均步数为 **2.67 步**（Collector 2 步、Reader 3 步、Writer 3 步，均值 $(2+3+3)/3 \approx 2.67$），单任务平均消耗 **74.67 tokens**（单次三阶段流水线共调用模型 8 次、合计 224 tokens）；而 Direct baseline 为固定 1 步、0 tokens。该开销差异完全符合架构预期：基线系统仅执行硬编码抓取与字符串拼接，不具备大模型推理与多角色协作能力；Mini AgentOS 以线性、可控的步数与 Token 开销，换取了可扩展的智能体决策循环、工具编排与细粒度可观测性。

#### （3）断点续跑恢复正确率分析（FIG-4，核心可靠性指标）

![FIG-4 断点续跑恢复正确率对比](../figures/fig4-recovery.png)

如图 FIG-4 所示，断点续跑恢复正确率直观体现了操作系统级内核与无状态脚本的本质区别：
- 在 Mock（20/20）与 arXiv（5/5）全部中断恢复试验中，Mini AgentOS 均准确从 SQLite 持久化快照回放至第 1 步（日志记录 `task.started(restored=true, from_step=1)`），跳过已完成的 `Collector` 与 `Reader` 第 1 步工具调用，继续完成剩余步骤并输出与不中断运行**字节级完全一致**的每日简报，**恢复正确率达到 100.0%**。
- 反观 Direct baseline，由于缺少状态持久化与检查点机制，进程一旦中断即丢失全部中间状态，无法执行断点恢复（记为 `N/A`，等效恢复率 `0%`），只能完全重跑且存在重复副作用风险。

### 4.4 实验小结

对照实验表明：Mini AgentOS 在保证 **100% 任务与工具调用成功率** 的基础上，以可控的多步决策开销（平均 2.67 步、74.67 tokens/任务），显著补齐了普通脚本所缺失的**多 Agent 协同、安全权限审计与 100% 断点续跑恢复能力**；同时通过真实 arXiv 缓存与离线降级设计，兼顾了真实数据接入与答辩现场的零网络依赖稳健性。
