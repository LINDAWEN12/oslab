# 录屏操作卡 REC-6：Web UI 四视图 + 人工确认

- **提供人**：交互 / 安全模块负责人
- **录制人**：录屏负责人
- **对应 PPT 页**：PPT-11（Web UI 四视图 + 人工确认）
- **建议时长**：60–90 秒
- **核心证明点**：`python -m cli web` 启动 FastAPI 面板；浏览器可见任务队列 / 执行轨迹 / 权限决策 / 快照四视图；`waiting_confirm` 任务可在页面上直接 approve / reject，效果与 CLI 一致并落到同一份 SQLite 审计。

---

## 1. 录前准备

1. 仓库根目录 + 虚拟环境。
2. 首次使用安装 Web 依赖：
   ```powershell
   python -m pip install -e ".[web]"
   ```
3. 制造一个挂起任务（页面才有 Approve / Reject 按钮）：
   ```powershell
   python scripts/demo_permissions.py --scenario confirm
   ```
   记下输出的 `task_id`（`rec-confirm-MMDD-HHMMSS`）。
4. 浏览器缩放 110%–125%，终端与浏览器并排，便于同屏展示“命令 → 页面”。

---

## 2. 录屏流程

### 步骤 A：启动 Web 面板

```powershell
python -m cli web --port 8000 --offline
```

**预期输出**：

```text
INFO:     Uvicorn running on http://127.0.0.1:8000 (Press CTRL+C to quit)
INFO:     Application startup complete.
```

**旁白**：“内核自带一个只读 Web 控制台，复用 CLI 的 `build_system`，数据直接来自 SQLite；服务只监听本机回环地址。”

### 步骤 B：打开页面看四视图

浏览器访问 `http://127.0.0.1:8000`，逐块指认：

1. **任务队列与调度**：左侧列表，每条显示 `goal / profile / id / step` 与状态徽标；刚才的 `rec-confirm-*` 显示为 **`waiting_confirm`（琥珀色）**。
2. **执行轨迹**：选中任务后按 step 展示 `task.started → model.called → tool.call → permission.decision → task.waiting_confirm`。
3. **工具与权限决策**：审计表（时间 / 工具 / 决策 / 原因 / 参数），可看到 `send_email confirm confirm_action`。
4. **快照**：已保存的 step 列表（chips）与最近快照 step。

**旁白**：“四个视图对应 docs/05 定义的四个订阅视图，页面每 2 秒轮询一次，不需要刷新。”

### 步骤 C：页面点 Approve

点击左侧 `rec-confirm-*` 任务 → 视图 2 上方出现 **Approve / Reject** 按钮 → 点击 **Approve**。

**预期画面**：

```text
已批准：done
```

- 左侧该任务徽标变为 `done`；
- 审计表新增 `send_email approve human confirmation`；
- 任务 `step` 前进（批准后续跑至完成）。

**旁白**：“页面按钮调用的是同一个 `runtime.resume`，与 CLI `confirm` 完全等价；批准后只执行一次挂起的工具，然后继续循环。”

### 步骤 D（可选）：页面点 Reject

再制造一个挂起任务（重复步骤 A 的脚本命令），刷新页面后选中新任务，点击 **Reject**：

```text
已拒绝：failed
```

审计表新增 `send_email reject human confirmation`，任务状态 `failed`，邮件副作用为 0。

---

## 3. 录屏与答辩防踩坑提示

- **默认只监听 `127.0.0.1`**，不会把本地 Agent 内核暴露到局域网；端口冲突时改用 `--port 8765`。
- **必须带 `--offline`**：否则批准后续跑会调用 `.env` 配置的真实模型。
- 页面 2 秒轮询一次；点击按钮后若状态未立刻变化，等 1–2 秒或再点一次任务即可（重复批准会被 409 拒绝，不会重复副作用）。
- 任务列表按 DB 中 `created_at` 排序；任务多时可滚动左侧列表，`waiting_confirm` 任务在最新位置。
- 文本面板仍可用：`python -m cli panel`，用于没有浏览器/演示环境异常时兜底。
- 若浏览器控制台或终端出现 500：检查是否旧进程占用同一 DB；本版本已对 SQLite 单连接做线程锁串行化，正常轮询不应再出现 `InterfaceError`。
