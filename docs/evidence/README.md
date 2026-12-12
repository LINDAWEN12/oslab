# 真实联调证据（B 项）

> 采集时间：2026-12-12；环境：Windows 11 + 仓库 `.venv`（Python 3.13）。
> 模型：`qwen3.8-flash`（OpenAI-compatible 端点，密钥在截图中已脱敏）；数据：真实 arXiv `cat:cs.CR`。
> 说明：`llm-check.png` / `arxiv-run.png` 由同名 `.log` 渲染而成（终端证据图，非屏幕截图）；`web-real-task.png` 为真实浏览器截图。

| 文件 | 证明点 |
|---|---|
| `llm-check.png` / `llm-check.log` | 真实 LLM 端点三项检查 `config / chat / tools` 全 PASS，`tool_calls` 可解析 |
| `arxiv-run.png` / `arxiv-run.log` | `--source arxiv` 真实抓取 5 样本，任务成功率/工具成功率/恢复正确率均 1.0，基线恢复正确率 N/A |
| `results-arxiv-run.csv` | 上述实验的 5 指标原始 CSV（含 `recovery_correctness`） |
| `real-submit.md` | 真实端到端任务：task id、6 步、40,385 tokens、工具调用链与审计（由 SQLite 记录生成） |
| `real-report-2026-12-10.md` | 真实任务生成的 Markdown 日报副本（基于当日 arXiv 摘要） |
| `web-real-task.png` | Web 面板中该真实任务的执行轨迹、6 个快照与权限决策 |

## 复现命令

```powershell
# 1) LLM 探活（约 2 次调用，费用极低）
python -m cli llm-check --tools

# 2) 真实 arXiv 数据实验（不调用 LLM）
python -m experiments.run --samples 5 --source arxiv --output experiments/raw/arxiv-evidence.csv

# 3) 真实端到端任务（真实模型 + 真实 arXiv）
$env:AGENTOS_USE_ARXIV = "1"
python -m cli submit "抓取 arXiv cs.CR 最新论文（最多 5 篇），读取论文池并筛选 2 篇，然后用 write_brief 生成 Markdown 日报到 ./workspace/reports/<今天日期>.md。请按 fetch_papers -> get_pool -> save_draft -> write_brief 的顺序调用工具，日期用 YYYY-MM-DD 格式。"

# 4) Web 回看
python -m cli web --port 8000 --offline    # 只读查看；真实任务已在库中
```

## 备注

- 真实任务生成的日报日期为 `2026-12-10`（模型按抓到的论文发布日期命名），不是采集当天；如需固定日期，可在任务目标中显式指定。
- 真实模型输出具有非确定性：工具顺序与文案可能变化，但 `write_brief` 的落盘路径仍受权限白名单约束。
- `--source arxiv` 的抓取结果会缓存在输出目录旁的 `arxiv-cache/`；断网时可复用缓存，失败会自动降级。
- 本目录只存放证据，不包含真实 API Key；`.env` 仍在 `.gitignore` 中。
