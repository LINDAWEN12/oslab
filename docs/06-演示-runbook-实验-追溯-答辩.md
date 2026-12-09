# Mini AgentOS — 演示脚本 / 对照实验 / 需求追溯 / 答辩预案

---

## 1. 演示 Runbook（答辩现场照此执行）

**场景**：每天跟踪网络安全（cs.CR）新论文 → Collector 抓取 → Reader 筛选/摘要 → Writer 生成每日简报。

| # | 操作 | 预期观察点 | 对应 PPT |
|---|---|---|---|
| 1 | `python -m cli run-daemon` | `task.enqueued`（定时触发）→ `task.activated(timer)` → 入队 | 第 10 页 Scheduler |
| 2 | 观察多 Agent | Collector→Reader→Writer 依次激活，`message.publish` 传论文列表 | 第 11/12 页 协作 |
| 3 | 查看某任务轨迹 | 面板"执行轨迹"按 step 展示 Build→Decide→Tool→Update | 第 7 页 Runtime |
| 4 | **断点续跑**：Reader 运行中 `Ctrl+C` 杀进程 → 重启 daemon | `task.started(restored=true, from_step=k)`，从 k+1 继续，最终结果一致 | 第 8 页 State |
| 5 | **权限-Allow**：读取工作目录内文件 | `permission.decision=allow` | 第 14 页 |
| 6 | **权限-Confirm**：触发 `send_email` | 状态 `waiting_confirm`，面板高亮；人工确认后继续 | 第 14 页 |
| 7 | **权限-Deny**：尝试写工作目录外 / 删除数据 | `permission.decision=deny`，无副作用 | 第 14 页 |
| 8 | **参数校验**：构造非法工具参数 | `tool.result(ok=false, error_code=invalid_args)` | 第 13 页 |
| 9 | 查看输出 | `workspace/reports/YYYY-MM-DD.md` 生成每日简报 | 结果 |

> 彩排要求：步骤 4（断点续跑）和 6（Confirm）必须单独彩排到**可稳定复现**，这是最容易被问的两个点。

---

## 2. 对照实验设计

**基线系统（Baseline）** = 无统一调度、无快照、无参数校验/权限的最小实现。

| 指标 | 定义 | 采集来源 | 期望方向 |
|---|---|---|---|
| 任务成功率 | done / 总任务 | `task.finished` | 本系统 ≥ 基线 |
| 工具调用成功率 | `tool.result.ok` / `tool.call` | 事件流 | 本系统 > 基线（有校验） |
| 平均步数 | 每任务步数均值 | `task.finished.steps` | 本系统更稳 |
| 平均 token | 每成功任务 token | `model.called.tokens` | 报告并分析 |
| 断点续跑恢复正确率 | 恢复后结果与不中断一致比例 | e2e 测试 | 本系统 100%，基线 0 |

**实验方法**：同一任务集（如 20 个论文跟踪任务，可 mock 模型/数据以稳定复现），本系统 vs 基线各跑一遍，汇总如上表。数据存 `experiments/results.csv`，报告用图表呈现。

> 提示：成功率是二元的，不足以体现效率，故同时报告工具调用成功率与步数/token（承接设计文档 §7）。

### 2.1 真实模型联调（分工 A 交付）

答辩前用 `llm-check` 一键探活真实端点，确认配置、chat、工具调用三条链路都通：

```bash
python -m cli llm-check            # 基础：config + chat + usage
python -m cli llm-check --tools   # 额外验证 tool_calls 解析（含 tool_call_id 回传）
python -m cli llm-check --json    # 输出 JSON 报告，便于 CI / 脚本判断
```

- 配置来自 `.env`（`LLM_BASE_URL` / `LLM_API_KEY` / `LLM_MODEL_NAME`），**真实密钥只写 `.env`，永不入仓**。
- 输出对 API Key 做脱敏（如 `sk-3***33bf`）；任一检查失败以 `exit 1` 返回并打印原因，绝不抛出异常。
- 同一脚本也可直接运行：`python -m scripts.smoke_llm [--tools] [--json]`。
- DeepSeek 示例：`LLM_BASE_URL=https://api.deepseek.com/v1`、`LLM_MODEL_NAME=deepseek-chat`。
  `deepseek-reasoner`(R1) 的 `reasoning_content` 已被忽略，不污染 `content`。

### 2.2 对照实验接真实数据（分工 A 交付）

```bash
python -m experiments.run --samples 20 --output experiments/results.csv                # 默认 mock，离线可复现
python -m experiments.run --samples 20 --source arxiv --output experiments/results.csv # 真实 arXiv
```

- `--source arxiv` 首轮真实抓取 `export.arxiv.org`，论文缓存在输出目录旁的 `arxiv-cache/`，
  之后可**离线复算**（"真实但可复现"）。
- 稳健化：同进程相邻请求 ≥3s 限速；按 `(query, limit)` 命中内存/磁盘缓存；
  网络或解析失败自动**降级到内置 mock**（可用 `degrade_to_mock=False` 关闭）。
- 这些逻辑由 `tests/contract/test_search_robustness.py`（10 项，离线 mock transport）覆盖，
  无需真实联网即可验证缓存命中、降级、限速路径。

### 2.3 向量记忆真模型联调（分工 B 交付，可复现）

长期记忆默认后端 `fulltext`（bigram 全文，零依赖）。切到 `vector` 用**真 embedding** 做语义召回，
默认模型 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`（多语，含中文；可用
环境变量 `AGENTOS_EMBED_MODEL` 覆盖为 `BAAI/bge-small-zh-v1.5` 等）。

**一次性准备（含 tokenizer；仅需一次，之后可完全离线）：**

```powershell
# 1) 安装可选依赖（务必让 huggingface_hub 留在 1.x，transformers 5.x 要求 <2.0）
python -m pip install -e ".[memory-vector]"
python -m pip install "huggingface_hub>=1.5,<2.0"

# 2) 预下载「全部」文件（权重 + tokenizer/ sentencepiece 词表），避免只下权重导致
#    “Unrecognized processing class” / tokenizer 缺失
python -c "from huggingface_hub import snapshot_download; print(snapshot_download('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', allow_patterns=['*.json','*.txt','*.model','sentencepiece*','tokenizer*','*.safetensors']))"
```

> 网络受限时可在同窗口设镜像 `$env:HF_ENDPOINT = "https://hf-mirror.com"` 后重跑第 2 步；
> 中途 429/断连就**重复执行同一条命令**，已下载文件会跳过、只补缺的。

**复现验证（目标 6/6 PASS）：**

```powershell
# 强制离线，证明 tokenizer/模型本地齐全（应输出 OFFLINE EMBED OK (2, 384)）
python -c "import os; os.environ['HF_HUB_OFFLINE']='1'; from sentence_transformers import SentenceTransformer; m=SentenceTransformer('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'); print('OFFLINE EMBED OK', m.encode(['发邮件通知','提示注入防御'], normalize_embeddings=True).shape)"

# 真模型体检：语义召回（中/英混写）/ 空查询 / 重启从库恢复 / 降级兜底
python scripts/smoke_memory_vector.py          # 人类可读
python scripts/smoke_memory_vector.py --json   # CI 用
```

`smoke_memory_vector.py` 退出码：`0` 全 PASS、`1` 有 FAIL、`2` 缺 `sentence-transformers`
（此时后端按设计**平滑降级**到全文，不影响主流程）。实测默认 multilingual 模型：

```
[PASS] semantic_recall_zh:    '如何防止 prompt injection 提示词注入' -> inj 居首
[PASS] semantic_recall_email: '发邮件通知' -> ['mail', 'inj']
[PASS] empty_query / restart_recovery / graceful_degrade
--- 6/6 PASS ---
```

**无模型环境**（CI / 评审机不便下载）仍可验证向量管线逻辑：`tests/contract/test_memory.py`
用确定性玩具 embedder 覆盖后端切换、语义排序、重启恢复、清空、降级、去重，`pytest -q` 全绿。

### 2.4 切换后端（config.yaml）

```yaml
memory:
  persistent_backend: "vector"                       # memory|fulltext(默认)|vector|fts
  persistent_backend_path: "data/memory.db"           # 仅 fts 用；相对路径按 PROJECT_ROOT 解析
```

- `vector` 无模型/断网 → 自动降级到全文，`backend.is_degraded == True`。
- `fts` 走 SQLite FTS5（trigram 分词，短中文子串可检索）；`persistent_backend_path` 指向独立库，
  **关闭进程再重开仍可检索**（`tests/contract/test_memory.py` 有覆盖）。

### 2.5 Web UI 四视图 + 人工确认（分工 C 交付）

现有 `panel/console.py` 是只读文本面板；Web UI 复用同一份 SQLite 数据，提供**队列 / 轨迹 / 权限 / 快照**四视图
与按钮式 confirm，显著提升答辩观感。路由见 `docs/08` §9（已冻结）。

```powershell
# 先准备数据（离线可复现），再起服务
python -m cli run-demo
python -m cli web --port 8000          # 浏览器打开 http://127.0.0.1:8000
python -m cli web --port 8000 --offline  # 用离线演示模型（不调真实 LLM）
```

**现场演示路径（对应 Runbook 步骤 6 的网页版）：**

| 操作 | 预期观察点 |
|---|---|
| 打开 `/`，看任务列表 | 每行显示 status / profile / step；`waiting_confirm` 高亮 |
| 点某任务 → 轨迹视图 | 按 step 展示 Build→Decide→Tool→Update 事件（`/api/tasks/{id}/events`） |
| 切权限视图 | 工具调用决策 allow / confirm / deny（`/audit`） |
| 切快照视图 | 已存快照步次与最新步（`/snapshots`） |
| 对挂起任务点 **Approve** | 页面状态转 `done`，审计新增 approve，邮件仅发送一次（幂等） |
| 对另一挂起任务点 **Reject** | 转 `FAILED(confirm_rejected)`，无副作用 |

- 只读路径直接查 SQLite；`confirm` 复用 `AgentRuntime.resume` 与 `_lock_for(task_id)`，与 CLI `confirm`、调度器互斥。
- 错误码：任务不存在 404、状态非 `waiting_confirm` 409、请求体非法 422（见 `test_web_api.py`）。
- 文本面板 `python -m cli panel` 仍可用，作为 CLI 兜底。

### 2.6 工程收口与 CI（分工 D 交付）

```powershell
# 锁文件复现安装（CI 同款）
python -m pip install -r requirements.lock
python -m pip install -e . --no-deps
python -m pytest -q          # 期望 124 passed
```

- CI（`.github/workflows/ci.yml`）：Windows + Linux × Python 3.11/3.12，按 `requirements.lock` 安装后跑 `pytest`，
  外加 `python -m cli run-demo` 冒烟 job；`ruff` 为**非阻塞**检查。
- 测试数字以 `pytest -q` 实测为准，README / `docs/07` / 本文件对齐到 **124**。

---

## 3. 需求 — 模块 — 代码 追溯矩阵

| PPT 页 | 要求 | 模块 | 代码文件 | 验收点 |
|---|---|---|---|---|
| 第 2/5 页 | 模型配置 | ModelConfig | `model_config.py` | 可切换模型不改调用方 |
| 第 2/5 页 | 能力接入 | Capability Registry | `capability.py` | 注册即导出 schema |
| 第 2/5 页 | 状态管理 | StateStore | `store.py` | 持久化 + 恢复 |
| 第 2/5 页 | 安全控制 | Permission | `permission.py` | 三态 |
| 第 2/5 页 | 任务运行 | Scheduler+Runtime | `scheduler.py`/`runtime.py` | 触发/调度/监控 |
| 第 7 页 | 执行循环 | AgentRuntime | `runtime.py` | 四步 + 四种终止 |
| 第 8 页 | 状态转移 | StateStore.transition | `store.py`/`runtime.py` | St→St+1 + 断点 |
| 第 9 页 | 三层记忆 | Memory | `memory.py` | working/session/persistent + 检索注入 |
| 第 10 页 | 三类触发+队列 | Scheduler | `scheduler.py` | Timer/Event/Dependency |
| 第 11/12 页 | 多 Agent 协作 | IPC | `ipc.py` | MessageBus + SharedState |
| 第 13 页 | 工具调用四步 | ToolRuntime | `tool_runtime.py` | 校验→权限→调用→标准化 |
| 第 14 页 | 权限三态 | Permission | `permission.py` | allow/confirm/deny |

---

## 4. 答辩 Q&A 预案

- **Q：你们和 AIOS 的区别？** 我们是课程级 Mini 内核，聚焦执行循环+状态+权限+调度的最小闭环；借鉴 AIOS 的模块划分（scheduler/memory/tool），但简化持久化与多租户，用 SQLite 快照替代其分布式存储。
- **Q：断点续跑怎么保证正确？** 每步增量快照落库（step + diff），恢复回放得到目标状态；e2e 测试断言"中断恢复结果 == 不中断结果"，恢复正确率 100%。
- **Q：Confirm 挂起后进程挂了怎么办？** 状态 `waiting_confirm` 持久化，启动自恢复扫描并等待人工确认，确认后从断点续跑。
- **Q：权限为什么不能只在工具里判断？** 权限是行为级、需要审计，与工具解耦才能统一策略（路径/域名/阈值白名单）并记录审计日志。
- **Q：并发下共享状态有竞态吗？** `SharedState.update` 用事务 + 锁保证原子读改写，契约测试验证并发写无竞态。
- **Q：为什么用全文本地记忆不用向量？** 长期记忆后端已抽象为 `PersistentBackend`，默认 `fulltext`（零依赖、可控），
  可一行配置切到 `vector`（真 embedding，多语模型）或 `fts`（SQLite FTS5）；缺模型/断网自动降级到全文，
  真模型联调见 §2.3（`scripts/smoke_memory_vector.py`，6/6 PASS）。
- **Q：参数校验和模型 schema 如何保证一致？** 同一 `args_model` 导出 tool schema 并用于校验，单一来源。
