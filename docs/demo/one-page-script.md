# Mini AgentOS — 演示一页纸脚本（I-1，打印照读）

> 用途：答辩现场演示提词卡。每步 = 命令 → 预期输出 → 对应 PPT 页。
> 录屏兜底：`docs/demo/demo.mp4`；任一步骤现场异常即切换到对应录屏片段。

**演示前检查**：① 虚拟环境已激活 ② 终端字体 ≥14pt ③ 如需首跑画面先清库 `Remove-Item -Recurse -Force data, workspace` ④ 录屏文件可正常播放。

| # | 命令 / 操作 | 预期输出（口播要点） | 对应 PPT |
|---|---|---|---|
| 1 | `python -m cli run-demo` | collector/reader/writer 三行 JSON 依次 `status=done`，末行 `简报输出: ./workspace/reports/<日期>.md`（依赖链依次激活） | PPT-7 / PPT-8 |
| 2 | `python -m cli panel`（或 `python -m cli web` 开浏览器） | 四视图：任务队列全 done；执行轨迹按 step 排列 Build→Decide→Tool→Update；权限决策；快照步次列表 | PPT-4 / PPT-11 |
| 3 | `python scripts/demo_breakpoint.py --phase crash` | Collector done；Reader 第 1 步落盘后 `[CRASH] 进程已中断！… step=1` | PPT-5 |
| 4 | `python scripts/demo_breakpoint.py --phase resume` | `task.started … "restored": true, "from_step": 1`；Reader/Writer 恢复完成；`[VERIFY] … 一致: True` | PPT-5 |
| 5 | 触发 confirm（Web UI 点 approve 或 `python -m cli confirm <task-id> approve`） | 任务 `waiting_confirm` 挂起 → 批准后幂等续跑至 done，审计日志留痕 | PPT-10 / PPT-11 |
| 6 | 演示 deny / invalid_args（照 REC-3/REC-5 操作卡） | `permission.decision=deny` 零副作用；`tool.result(ok=false, error_code=invalid_args)` | PPT-9 / PPT-10 |
| 7 | `python -m cli llm-check --tools`（联网） | DeepSeek 真实端点三项检查 PASS | PPT-12 |
| 8 | 打开 `workspace/reports/<日期>.md` | 当日 cs.CR 论文简报（标题 + 摘要列表） | PPT-14 |
| 9 | `python -m pytest -q`（备用，时间充裕时） | `124 passed` | PPT-13 |

**节奏建议**：步骤 1–2 约 1.5 分钟；3–4（断点续跑，核心亮点）约 1.5 分钟；5–6 约 1.5 分钟；7–8 约 1 分钟。全程控制在 6 分钟内，留 Q&A 余量。

**应急预案**：
- 网络异常 → 跳过步骤 7，切录屏 REC-7 静态帧，口播"真实联调已完成，证据见 PPT-12"。
- 断点续跑现场异常 → 切录屏 REC-2，并指出 e2e 测试 `tests/e2e/test_breakpoint.py` 4/4 通过的书面证据。
- 任何命令报错 → 不现场调试，直接切录屏对应片段，会后排查。
