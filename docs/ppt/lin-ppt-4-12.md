# Mini AgentOS — PPT 个人部分素材稿（林：PPT-4 / PPT-12）

> 说明：按分工要求，本稿仅交付 **文字内容 + 对应配图路径 + 演讲口播要点**；全册版式统一与串联由 **郭** 在收齐四人素材后处理。
> 素材基线：`main` 分支，`python -m pytest -q` → **124 passed**。

---

## PPT-4：执行管理 —— 四步循环 + 四种终止

- **配图**：`docs/figures/fig6-loop.png`（FIG-6 四步执行循环 / 状态转移）
- **核心主旨**：Runtime 把"一次 Agent 决策"做成一个**显式状态机**——固定四步、每步落盘、四种终止条件明确覆盖，模型输出始终被视为不可信输入。

### 页面要点（建议左图右文：左侧 FIG-6 循环图，右侧四步与终止表）

1. **状态转移公式（页首一行大字）**
   - `S_{t+1} = f_θ(S_t, o_t)`：第 `t` 步状态 + 观察 → 下一步状态；`θ` 即模型，但状态与副作用由内核掌控。
2. **固定四步（`agentos/runtime.py::_run_loop`）**

   | 步 | 名称 | 实现 | 说明 |
   |---|---|---|---|
   | ① | **Build Context** | `Memory.build_context(state)` | 系统提示 + 工作记忆 + 会话历史 + 长期记忆检索，按 token 预算裁剪 |
   | ② | **LLM Decide** | `LLMClient.chat(tools=…)` | 返回 `stop / tool_calls / error`；网络异常归一为 `finish_reason=ERROR`，不向循环抛异常 |
   | ③ | **Tool Execute** | `ToolRuntime.execute()` | 参数校验 → 权限判定 → 执行 → 结果标准化（四步中间件） |
   | ④ | **Update State** | `save(state)` + `checkpoint(step)` | 写入 messages / last_observation / status / usage，每步落 SQLite 快照 |

3. **四种终止条件（任一命中即写终态返回）**

   | 终止 | 触发 | 终态 | error |
   |---|---|---|---|
   | Goal Done | 模型返回无 tool_calls 的最终答案 | `DONE` | — |
   | Max Steps | `step >= max_steps`（默认 20） | `FAILED` | `max_steps` |
   | Timeout | 累计耗时超 `timeout_sec`（默认 300s） | `TIMEOUT` | `timeout` |
   | Error | 模型错误 / 工具链路异常 / 未捕获异常 | `FAILED` | `model_error` / 异常类型 |

   > 补充：`CONFIRM` 挂起不是失败——状态置 `WAITING_CONFIRM` 并返回，等人工决策后 `resume()` 续跑。所以执行状态全集是 `PENDING / RUNNING / WAITING_CONFIRM / DONE / FAILED / TIMEOUT`。
4. **为什么"每步落盘"**：`checkpoint` 只存增量 diff，恢复时按步回放。这让"四步循环"天然具备断点续跑能力——PPT-5 会把恢复正确率的数据摊开，本节只强调**循环与持久化是同一件事**。
5. **一致性保障**：单任务粒度 `asyncio.Lock`（`_lock_for(task_id)`），同一任务不会被并发跑两遍；`execute` 整体受剩余超时时间约束（`asyncio.wait_for`）。

### 演讲提示（35 秒）
> "执行管理是内核的心脏。我们不把 Agent 看成一问一答的聊天，而看成一个状态机：S_t+1 = f(S_t, o_t)。落地就是固定四步——建上下文、模型决策、工具执行、更新状态，四步走完立刻把状态和增量快照落盘。循环怎么结束？四种出口都是显式的：目标达成 DONE、步数超限、超时、出错，各自有明确终态和 error code。还有第五种特殊出口——需要人工确认时挂起，不算失败。这样执行过程既可控又完全可观测。"

---

## PPT-12：真实模型与真实数据（OpenAI-compatible 端点 / arXiv）

- **配图**：`docs/evidence/llm-check.png`（真实端点三检查 PASS）＋ `docs/evidence/arxiv-run.png`（真实 arXiv 抓取实验结果）
  - 备选/补充：`docs/evidence/web-real-task.png`（Web 面板回看真实任务轨迹）
- **核心主旨**：演示**默认离线可复现**，但同一份代码可一键切到**真实模型 + 真实 arXiv 数据**，并有日志、CSV、产物三层证据可查。

### 页面要点（建议上"三段证据"三栏、下"一条命令切换"）

1. **真机联调：`python -m cli llm-check --tools`**
   - 对 OpenAI-compatible 端点依次校验三项：`config`（端点/模型/密钥脱敏）/ `chat`（真实往返）/ `tools`（`tool_calls` 解析、`tool_call_id` 可回传）。
   - 本次实测：**config / chat / tools 全 PASS**，返回 `content='二'`、`usage={prompt:73, completion:104}`、`tool_calls=[echo("ping")]`。
   - 工程细节：API Key 全程脱敏（`sk-w***UdVg`），失败 `exit 1` 且不抛栈；`--json` 可给 CI 消费。
2. **真实数据：`python -m experiments.run --samples 5 --source arxiv`**
   - 通过 `export.arxiv.org` 真实抓取 `cat:cs.CR` 最新论文，落盘 `arxiv-cache/`，之后离线可复算。
   - 实测 5 样本：任务成功率 / 工具成功率 / **恢复正确率均 1.0**，均值 2.67 步、74.67 tokens；基线恢复正确率 `N/A`。
3. **真实端到端任务（最有说服力的一张）**
   - 真实模型 + 真实 arXiv 跑完整流水线：`fetch_papers → get_pool → save_draft → write_brief → read_file`，共 **6 步、40,385 tokens**，产出 `workspace/reports/2026-12-10.md`（真实 cs.CR 简报）。
   - 全程 `audit_log` 5 条决策均为 `allow`；`send_email` / `delete_data` 未被调用——**真实模型下权限仍在白名单内生效**。
4. **重新拉真实结果的"一道开关"**

   ```powershell
   python -m cli llm-check --tools                                   # ① 端点探活（几毛钱）
   python -m experiments.run --samples 5 --source arxiv              # ② 真实数据实验
   $env:AGENTOS_USE_ARXIV = "1"; python -m cli submit "<论文跟踪目标>" # ③ 真实端到端任务
   ```

5. **可信性设计（老师可能追问的点）**
   - **真实但可复现**：arXiv 首次抓取即缓存 + ≥3s 限速 + 断网自动降级 mock，不写错误的缓存；
   - **真实模型不确定，但约束不变**：工具顺序/文案可能变，但落盘路径仍受 `workspace_allowlist` 约束、每步仍落快照；
   - **密钥不入库**：`.env` 在 `.gitignore`，`.env.example` 只留模板。

### 演讲提示（40 秒）
> "我们的演示默认离线、确定性、可复现，但这不代表只能跑玩具数据。右上角是真实 OpenAI-compatible 端点的探活：配置、对话、工具调用三项全 PASS，工具调用能正确解析。右边是真实 arXiv cs.CR 的五样本实验，三项成功率都是 100%，基线没有恢复能力。下面这条更硬：真实模型 + 真实 arXiv 跑完整流水线的记录——6 步、4 万 token，真的抓到了当天 5 篇论文、筛出 2 篇写成了日报，而且审计日志显示权限依然全部在掌控之内。一条环境变量就能从离线切到真实，答辩现场网络不行我们就退回离线，证据都在这里。"

---

## 附：与其它页/章节的衔接

1. PPT-4 的 FIG-6 与报告 §3.1 共用；PPT-12 的截图与报告 §1（成果概览）、§7（结论）及 `docs/evidence/README.md` 共用。
2. PPT-4 结尾"每步落盘 → 断点续跑"直接交给 **陈的 PPT-5**，不要重复讲快照数据结构；PPT-5 负责恢复正确率数据，本节只讲机制。
3. PPT-12 与 **郭的 PPT-14（演示回放）** 区分：PPT-12 讲"真实联调证据"，PPT-14 讲"现场演示流程与录屏兜底"。
