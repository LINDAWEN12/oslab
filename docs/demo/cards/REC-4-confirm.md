# 录屏操作卡 REC-4：权限 Confirm（挂起 → 人工批准 / 拒绝 + 审计）

- **提供人**：交互 / 安全模块负责人
- **录制人**：录屏负责人
- **对应 PPT 页**：PPT-10（权限三态 + 审计）
- **建议时长**：60–90 秒
- **核心证明点**：`send_email` 触发 `CONFIRM`，任务进入 `waiting_confirm` 并落库；人工 `approve` 后只执行一次（重复批准幂等）；`reject` 转为 `FAILED(confirm_rejected)` 且无副作用；approve / reject 均写入审计。

---

## 1. 录前准备

1. 仓库根目录 + 虚拟环境；字体 14–16pt。
2. 确认命令带 `--offline`：避免 `.env` 里配置的真实模型被调用（本片段不需要网络，也不产生费用）。
3. 建议开两个终端：左侧跑脚本制造挂起，右侧执行 CLI 确认；画面更接近“人工确认”的真实流程。

---

## 2. 录屏流程

### 步骤 A：制造挂起任务

```powershell
python scripts/demo_permissions.py --scenario confirm
```

**预期输出（重点特写）**：

```text
REC-4  权限 Confirm（send_email -> waiting_confirm -> 人工 approve/reject）
  任务: rec-confirm-1212-134312
  状态: waiting_confirm（期望 waiting_confirm）
  挂起调用: {"args": {"to": "demo@example.test", "subject": "Mini AgentOS 演示"},
             "call_id": "demo-send-email", "permission": "confirm", "step": 1, "tool": "send_email"}

--- audit_log（SQLite）---
  send_email   confirm  confirm_action

下一步（另开终端，按上行实际 task_id 复制）:
  python -m cli confirm rec-confirm-1212-134312 approve --offline
  ...
```

**旁白**：“发邮件是敏感操作，权限引擎返回 `CONFIRM`。内核没有替人做决定，而是把待确认调用写进 `pending_confirm`，任务状态置为 `waiting_confirm` 并持久化——此时工具还没执行，也不会发信。”

### 步骤 B：人工批准（幂等）

复制步骤 A 输出的实际 `task_id`，在另一个终端执行：

```powershell
python -m cli confirm rec-confirm-1212-134312 approve --offline
```

**预期输出**：

```json
{"task_id": "rec-confirm-1212-134312", "status": "done", "answer": "...", "steps": 3, "error": null}
```

紧接着**再执行一次同一条命令**：

```json
{"task_id": "rec-confirm-1212-134312", "status": "done", ...}
```

**旁白**：“第一次批准先复核权限、执行一次 `send_email`，再继续跑完循环；第二次批准看到任务已是终态，直接返回 `done`，**不会重复发信**——这就是契约要求的幂等。”

> 说明：`--offline` 下续跑使用内置演示模型，`answer` 文案可能显示“论文抓取”等示例内容，属正常现象；本片段请把注意力放在 **`waiting_confirm → done`** 与下方审计行。

### 步骤 C：查看审计

```powershell
python -m cli panel
```

在视图 3 可看到该任务的权限决策；`approve` 行由 `ToolRuntime._record_approval` 写入。**注意**：一次批准会看到两条 `confirm`（挂起时判定 + 批准时复核）和一条 `approve`（人工决定），三者都是真实发生的决策。

### 步骤 D：拒绝路径（无副作用）

```powershell
python scripts/demo_permissions.py --scenario confirm --decide reject
```

**预期输出**：

```text
  人工决策: reject
  续跑结果: status=failed, error=confirm_rejected
  邮件副作用: 新增 0 条（approve=1，reject=0）

--- audit_log（SQLite）---
  send_email   confirm  confirm_action
  send_email   reject   human confirmation
```

**旁白**：“拒绝不会调用工具：任务直接进入 `FAILED(confirm_rejected)`，邮件副作用为 0，审计留下一条 `reject / human confirmation`。”

---

## 3. 录屏与答辩防踩坑提示

- **必须带 `--offline`**：否则 `cli confirm` 会用 `.env` 配置的真实模型续跑，既产生费用，也不可复现。
- `task_id` 每次运行都不同（`rec-confirm-MMDD-HHMMSS`）；**照抄终端打印的行**，不要照抄本文档的时间戳。
- 想用一条命令看清“批准全流程”（答案文案更干净），可执行：
  ```powershell
  python scripts/demo_permissions.py --scenario confirm --decide approve
  ```
  它会用脚本内置的离线模型续跑，最后输出 `演示：邮件已发送（离线模型）`。
- 若被问“为什么批准后还有一次模型调用”，回答：批准只是放行被挂起的工具调用，Runtime 随后继续四步循环，直到模型给出最终答案或命中终止条件。
