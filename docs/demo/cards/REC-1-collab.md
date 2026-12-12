# 录屏操作卡 REC-1：启动与多 Agent 协作（调度与依赖链）

- **提供人**：郭（自定）
- **录制人**：郭
- **对应 PPT 页**：PPT-7（任务调度）、PPT-8（协作通信）、PPT-14（演示回放）
- **建议时长**：60–90 秒
- **核心证明点**：一条命令启动后，Scheduler 依据依赖拓扑依次激活 Collector → Reader → Writer 三个角色；论文数据经 SharedState（共享状态）在 Agent 之间传递；最终生成当日 Markdown 简报。全流程离线可复现。

---

## 1. 录前准备

1. 终端切到仓库根目录，确保虚拟环境已激活（命令以 `python` 为例）。
2. **为获得干净的首跑画面**，删除上一次演示的本地数据（演示数据，可安全删除）：
   ```powershell
   Remove-Item -Recurse -Force data, workspace -ErrorAction SilentlyContinue
   ```
3. 清屏并把终端字体调大（建议 14–16pt），确保 `task_id`、`status=done`、`steps` 等关键字清晰可读。

---

## 2. 推荐录屏流程

### 步骤 A：一键启动演示流水线

执行命令：

```powershell
python -m cli run-demo
```

**预期画面与旁白要点**：
- 依次输出三行 JSON 结果（顺序即依赖拓扑激活顺序）：
  ```text
  {"task_id": "papers-YYYY-MM-DD-collector", "status": "done", ... "steps": 2, ...}
  {"task_id": "papers-YYYY-MM-DD-reader", "status": "done", ... "steps": 3, ...}
  {"task_id": "papers-YYYY-MM-DD-writer", "status": "done", ... "steps": 3, ...}
  简报输出: ./workspace/reports/YYYY-MM-DD.md
  ```
- **旁白**：“Scheduler 从 SQLite 队列取出任务，Reader 声明依赖 Collector、Writer 声明依赖 Reader；前序任务 DONE 后依赖触发器通过回调立刻激活下游，无需轮询。”

### 步骤 B：面板回看调度与协作证据

执行命令：

```powershell
python -m cli panel
```

**预期画面与旁白要点（重点特写两处）**：
1. 视图 1「Task queue / scheduler」：三个任务均为 `done`，可见 `depends_on` 依赖声明。
2. 视图 2「Agent execution trace」：`task.enqueued` → `task.activated (reason=dependency)` → 各步 `model.called` / `tool.call` / `tool.result` 按 step 排列，体现 Collector 先完成、Reader/Writer 依次被依赖激活。
- **旁白**：“三个 Agent 之间不直接喊话：论文列表由 Collector 写入共享状态的 `papers` 键，Reader 从池中读取、筛选后写入 `draft` 键，Writer 读取草稿生成简报——数据走共享状态，信号走依赖触发。”

### 步骤 C：展示最终产物

```powershell
notepad workspace\reports\YYYY-MM-DD.md
```

（或在文件管理器中双击打开）展示每日论文简报的标题、论文条目与摘要。

---

## 3. 录屏与答辩防踩坑提示

- **关于 `message.publish`**：当前演示链路的数据传递走 SharedState（共享状态），消息总线 `MessageBus` 作为通用 IPC 原语由契约测试覆盖（不丢不乱序、并发写无竞态、背压），`run-demo` 画面里**不会出现** `message.publish` 事件。录屏旁白与 PPT 措辞请以“共享状态 + 依赖触发”为准，如需展示总线可补录 `python -m pytest tests/contract/test_ipc.py -v` 的通过画面。
- **同一天重复录制**：任务 ID 按日期生成，同一天重跑 `run-demo` 会直接命中已完成状态、不会重新执行。重录前务必执行第 1 节步骤 2 清库。
- 若需展示 Web 版面板，可用 `python -m cli web --offline` 起服务后录制四视图（详见 REC-6 操作卡）。
