# Mini AgentOS — 事件与日志 Schema

> 只读可视化面板订阅本事件流。**内核产生方与面板消费方以此为准，字段变动须双方同步。**

---

## 1. 事件统一信封

```python
@dataclass
class Event:
    id: str            # uuid
    ts: float          # time.time()
    type: str          # 见 §2 枚举
    task_id: str | None
    agent: str | None  # agent_profile
    step: int | None
    data: dict         # 事件负载，按 type 定义
```

传输：进程内 `asyncio.Queue`（有界）；可选持久化到 `events` 表或 JSONL 文件供面板回放。

### `snapshot.restored` 正式负载与产生点

```json
{
  "step": 3,              // 实际恢复到的步次（= 快照 MAX(step) 或显式请求步）
  "requested_step": null, // restore(task_id, step) 的入参；null 表示"最近一次快照"
  "source": "latest"      // latest | explicit
}
```

- **产生点**：`StateStore.restore(task_id, step)` 成功回放出状态后发布；另在 `AgentRuntime.run` 入口发现续跑时（`task.started.restored=true`）对应发布一条，`step` 取续跑起点。
- **失败语义**：`restore` 返回 `None`（无快照）时**不**发布该事件。
- **面板用途**：快照列表视图的"恢复入口"点击后回放该事件，展示恢复到的步次与来源。

---

## 2. 事件类型与负载

| type | data 字段 | 产生点 | 面板用途 |
|---|---|---|---|
| `task.enqueued` | `goal, profile, trigger` | Scheduler.submit | 队列视图 |
| `task.activated` | `reason`(timer/event/dependency) | Scheduler 激活 | 调度状态 |
| `task.started` | `restored`(bool), `from_step` | Runtime.run 入口 | 执行轨迹 |
| `state.changed` | `step, changed_keys` | Runtime 每步 | 轨迹时间线 |
| `model.called` | `finish_reason, tokens` | Runtime 调模型后 | 轨迹 |
| `tool.call` | `name, args` | ToolRuntime 参数校验前 | 工具调用记录 |
| `tool.result` | `name, ok, error_code` | ToolRuntime 返回 | 工具调用记录 |
| `permission.decision` | `tool, decision, reason` | Permission.check | 权限决策记录 |
| `task.waiting_confirm` | `tool, args` | ToolRuntime CONFIRM 分支 | 权限记录 |
| `message.publish` | `topic, msg_id, sender` | MessageBus.publish | IPC |
| `snapshot.saved` | `step` | StateStore.checkpoint | 快照列表 |
| `snapshot.restored` | `step, requested_step, source`(latest/explicit) | StateStore.restore（或 Runtime.run 入口恢复成功时） | 快照列表 / 恢复入口 |
| `task.finished` | `status, steps, tokens, error` | Runtime.run 返回 | 队列/轨迹收尾 |
| `runtime.error` | `error, step` | Runtime 异常兜底 | 异常 |

---

## 3. 面板四个视图与数据来源

| 视图 | 订阅事件 | 展示 |
|---|---|---|
| 任务队列与调度 | `task.enqueued/activated/started/finished` | 队列、并发、依赖拓扑 |
| 单一 Agent 执行轨迹 | `state.changed/model.called/tool.*` | 按 step 时间线 |
| 工具调用与权限决策 | `tool.call/tool.result/permission.decision/waiting_confirm` | 决策表（Allow/Confirm/Deny） |
| 快照列表与恢复入口 | `snapshot.saved/snapshot.restored` | step 列表，点击查看/恢复 |

---

## 4. 日志级别与格式

- 结构化日志，JSON 一行一条；字段复用信封 + `level`。
- 级别：`INFO`（正常事件）、`WARN`（重试、降级）、`ERROR`（工具/模型失败）。
- 审计日志单独落 `audit_log` 表（见数据模型文档），用于安全合规与实验统计。

---

## 5. 指标采集（对照实验用）

从事件流聚合：
- 任务成功率：`task.finished.status == done` 占比。
- 工具调用成功率：`tool.result.ok==true` / `tool.call` 总数。
- 平均步数：`task.finished.steps` 均值。
- token 消耗：`model.called.tokens` 累加。
- 断点续跑正确率：`task.started.restored==true` 的任务中，`finished.status` 与不中断基线一致的比例。
