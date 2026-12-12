# 录屏操作卡 REC-2：断点续跑（状态存储与跨进程恢复）

- **提供人**：陈
- **录制人**：郭
- **对应 PPT 页**：PPT-5（状态存储与断点续跑）、PPT-14（演示回放）
- **建议时长**：60–90 秒
- **核心证明点**：进程在执行中途崩溃/退出后，SQLite 增量快照保留了已完成步骤；新进程重启后自动从 `from_step=1` 恢复（`restored=true`），不重跑已完成步骤，最终产物与不中断运行字节级一致，且可连续复现 ≥2 次。

---

## 1. 录前准备

1. 终端切到仓库根目录，确保虚拟环境已激活（以下命令以 `.venv\Scripts\python.exe` 为例，若已激活可简写为 `python`）。
2. 清屏并把终端字体调大（建议 14–16pt），确保 `restored`、`from_step`、`True` 等关键字清晰可读。

---

## 2. 推荐录屏流程（分两步展示真实跨进程重启）

### 步骤 A：阶段 1 — 执行到中途模拟崩溃退出

执行命令：

```powershell
python scripts/demo_breakpoint.py --phase crash
```

**预期画面与旁白要点**：
- Collector 正常完成（`status=done, steps=2`）。
- Reader 执行第 1 步（`get_pool`）并落盘 SQLite 增量快照后，模拟进程中断退出：
  ```text
  [CRASH] 进程已中断！SQLite 已持久化最新快照: task=papers-YYYY-MM-DD-reader, step=1, status=running
  ```
- **旁白**：“此时原进程已经退出，但 `StateStore` 已经把第 1 步的状态增量快照持久化到了 SQLite 中。”

### 步骤 B：阶段 2 — 全新进程重启并断点续跑

执行命令：

```powershell
python scripts/demo_breakpoint.py --phase resume
```

**预期画面与旁白要点（重点特写高亮这 3 行）**：
1. 重启恢复事件（证明从断点而非从头重跑）：
   ```text
   [EVENT] task.started task=papers-YYYY-MM-DD-reader data={"restored": true, "from_step": 1}
   ```
2. 后续正常完成：
   ```text
   Reader 恢复完成: status=done, total_steps=3, answer=Reader 已筛选并保存两篇论文摘要。
   Writer 后续完成: status=done, total_steps=3, answer=Writer 已生成每日简报。
   ```
3. 与不中断运行结果字节级一致性校验：
   ```text
   [VERIFY] 断点续跑产物 vs 不中断运行产物一致: True (bytes=470)
   ```

### 步骤 C：连续复现 ≥2 次 + e2e 证据补强

执行命令：

```powershell
python scripts/demo_breakpoint.py --phase all --runs 2
python -m pytest tests/e2e/test_breakpoint.py -v
```

**预期画面**：
- 连续 2 轮断点续跑均输出 `=== 总结: PASS (2/2) ===`。
- `test_breakpoint.py` 4/4 PASSED（同时覆盖跨库重开恢复 + `waiting_confirm` 挂起恢复幂等性）。

---

## 3. 录屏与答辩防踩坑提示

- **为什么不用 `run-demo` 手动按 `Ctrl+C`？** 离线演示模型 `PaperDemoModel` 单次运行仅需几十毫秒，手按 `Ctrl+C` 几乎无法稳定卡在 Reader 的第 1 步；`scripts/demo_breakpoint.py` 走的完全是真实的 `AgentRuntime` + `StateStore` + SQLite 跨进程重开路径，能保证 100% 稳定复现。
- 若同时在 Web UI 展示快照，可在执行完步骤 B 后查看 `/snapshots` 视图（或用默认库 `python -m cli panel`），展示快照步次记录。
