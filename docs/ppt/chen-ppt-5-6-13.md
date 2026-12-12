# Mini AgentOS — PPT 个人部分素材稿（陈：PPT-5 / PPT-6 / PPT-13）

> 说明：按分工要求，本稿仅交付 **文字内容 + 对应配图路径 + 演讲口播要点**，全册版式与串联由**郭**统一处理。

---

## PPT-5：状态存储与断点续跑

- **配图**：`docs/figures/fig4-recovery.png`（FIG-4 断点续跑恢复正确率对比）
- **核心主旨**：通过 SQLite（WAL）持久化 + 增量快照，让长任务在进程崩溃或人工确认挂起后可精确恢复、零重复副作用。

### 页面要点（建议左文右图）

1. **为什么需要独立状态存储？**
   - 普通脚本/框架把上下文保存在进程内存中，一旦崩溃或超时，中间结果全部丢失。
   - Mini AgentOS 将状态抽象为可序列化的 `AgentState`，由 `StateStore`（`agentos/store.py`）统一托管。
2. **SQLite 持久化与增量快照机制**
   - **单连接 + 异步锁串行写 + WAL 模式**：通过 `asyncio.to_thread` 释放事件循环，支持 Web/CLI 并发读取与原子状态迁移。
   - **基线全量 + 每步增量 Diff**：每完成一步（`Build → Decide → Tool → Update`）自动落盘快照，恢复时按步回放重建目标状态 `S_t`。
3. **两类恢复路径**
   - **异常/崩溃断点续跑**：重启后 `store.restore(task_id)` 恢复最新快照，发出 `task.started(restored=true, from_step=k)`，从 `k+1` 步继续执行。
   - **人工确认跨重启挂起**：`waiting_confirm` 持久化落库；重启后执行 `confirm approve/reject` 幂等续跑，高风险工具（如发邮件）严格仅执行一次。
4. **实测结果（引用右图 FIG-4）**
   - Mock 20 样本 & arXiv 5 样本在 Reader 第 1 步落盘后强制中断并跨进程重启，**恢复正确率 100.0%（20/20、5/5）**，最终日报与不中断运行字节级一致；无状态基线为 **N/A（0%）**。

### 演讲提示（30 秒）
> “断点续跑是我们作为 AgentOS 内核的核心能力之一。每执行完一步，内核都会把状态差异作为增量快照落盘到 SQLite。右图是我们在 20 组 Mock 和 5 组真实 arXiv 任务上的断电重开实测：Mini AgentOS 100% 从断点精确恢复且最终产物与不中断完全一致，而无状态直连基线一旦中断就无法恢复。”

---

## PPT-6：记忆机制（三层架构 + 4 种可插拔后端）

- **配图**：REC-8 截图（`python scripts/smoke_memory_vector.py` 6/6 PASS 终端图；若未贴图可用本页下方结构表代替）
- **核心主旨**：参考操作系统存储层次，将上下文分为 Working / Session / Persistent 三层，并在长期记忆层提供 4 种可插拔后端与自动降级兜底。

### 页面要点（建议上结构表 + 下后端与实测）

1. **三层记忆分层（`agentos/memory.py`）**
   | 层级 | 作用范围 | 实现与约束 |
   |---|---|---|
   | **Working（工作记忆）** | 当前任务最近 N 步 | 滑动窗口 `deque(maxlen=working_window)`，按 `token_budget` 自动裁剪，保证 `messages[0]` 为系统提示、末条为最新观测 |
   | **Session（会话记忆）** | 单任务全过程历史 | 落 SQLite `memory` 表（按 `task_id` 与时间戳有序检索），支持审计与追溯 |
   | **Persistent（长期记忆）** | 跨任务/跨会话经验 | 基于 `PersistentBackend` 协议检索注入，支持 `meta.unique_key` 去重（防止重复处理同一篇论文） |

2. **4 种长期记忆后端（`agentos/memory_backends.py`，一行 `config.yaml` 切换）**
   - `fulltext` / `memory`（默认）：内存倒排 + bigram 打分，零外部依赖、完全离线可控。
   - `vector`：接入 `sentence-transformers`（默认 `paraphrase-multilingual-MiniLM-L12-v2`，384 维多语向量），支持中英混写语义召回与 SQLite 重启恢复。
   - `fts`：基于 SQLite FTS5（trigram 分词）的持久化全文检索，进程重启无需重新编码。

3. **工程稳健性：非阻塞 + 自动降级**
   - 检索走 `asyncio.to_thread` 不阻塞调度事件循环；
   - `vector` 在无依赖、离线或模型异常时自动平滑降级到 `fulltext`（`is_degraded=True`），永不拖垮主流程。
   - 真模型联调（`smoke_memory_vector.py`）：模型加载、中文/邮件语义召回、空查询、重启恢复、异常降级 **6/6 PASS**。

### 演讲提示（30 秒）
> “记忆模块借用了操作系统的分级存储思想：短期 Working 层用滑动窗口和 Token 预算防上下文溢出；中期 Session 层存单任务历史；长期 Persistent 层做了后端抽象，默认零依赖全文检索，也能一行配置切到真向量语义检索或 SQLite FTS5，且断网缺模型时会自动平滑降级，保证内核高可用。”

---

## PPT-13：对照实验与核心指标分析

- **配图**：
  - `docs/figures/fig1-success.png`（FIG-1 任务成功率）
  - `docs/figures/fig2-tool.png`（FIG-2 工具调用成功率）
  - `docs/figures/fig3-steps-token.png`（FIG-3 平均步数与 Token 开销）
  - `docs/figures/fig4-recovery.png`（FIG-4 断点续跑恢复正确率）
  - *（排版建议：本页放 2×2 四图网格或左表 + 右边放 FIG-3 & FIG-4 重点图，其余两图做小缩略/副图）*

### 页面要点

1. **实验设置（`experiments/run.py` + `experiments/plot.py` 一键复现）**
   - **对照对象**：`Mini AgentOS`（Collector → Reader → Writer 协作流水线 + 调度/快照/权限/校验） vs `Direct baseline`（无状态、无快照、无权限校验的单次直连脚本）。
   - **两组数据集**：离线可复现 **Mock 数据集（n=20）** + 真实 **arXiv cs.CR 数据集（n=5，首次抓取落盘 `arxiv-cache/`，断网可复算）**。

2. **5 项指标汇总表（Mock n=20 / arXiv n=5 结果一致）**

   | 评估指标 | Mini AgentOS | Direct baseline | 对比结论 |
   |---|---:|---:|---|
   | **任务成功率** | **100.0%** | 100.0% | 三阶段多 Agent 流水线全链路稳定完成 |
   | **工具调用成功率** | **100.0%** | 100.0% | 全部经过 Schema 参数校验与权限三态门控 |
   | **每任务平均步数** | **2.67 步** | 1.00 步 | 对应多步推理与工具交互循环（Collector 2 步、Reader/Writer 各 3 步） |
   | **每成功任务平均 Token** | **74.7 tokens** | 0（无 LLM） | 基线为硬编码直连脚本，无智能体决策能力 |
   | **断点续跑恢复正确率** | **100.0%（20/20，5/5）** | **N/A（0%）** | **核心差异指标**：中断后精确续跑且产物完全一致 |

3. **核心结论（回应“为何步数/Token 更高”）**
   - 相比一次性直连脚本，Mini AgentOS 引入了适度且可控的执行开销（平均 2.67 步、74.7 tokens/任务），**换取了多 Agent 协作、工具参数校验、权限三态审计以及 100% 断点续跑可靠性**；
   - 在真实 arXiv 数据源下结合限速、本地缓存与 Mock 降级策略，实现“真实数据 + 断网不崩 + 完全可复现”。

### 演讲提示（40 秒）
> “我们在 20 组 Mock 和 5 组真实 arXiv 任务上把 Mini AgentOS 与无状态直连基线做了 5 项指标对照。正常情况下双方任务和工具成功率都是 100%，但我们并没有只看成功率：从 FIG-3 可以看到，AgentOS 用平均 2.67 步、74.7 个 Token 的可控开销，换来了多智能体协作和完整安全校验；而在最关键的可靠性指标 FIG-4 上，任务中途崩溃重启后，AgentOS 恢复正确率达到 100%，而直连基线完全不具备恢复能力。”
