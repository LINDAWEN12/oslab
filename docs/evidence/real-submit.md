# 真实端到端演示证据（真实 arXiv + 真实模型）

> 采集时间：2026-12-12；模型：qwen3.8-flash（OpenAI-compatible 端点）；数据：arXiv `cat:cs.CR`。
> 本文件由 SQLite 运行记录生成，配合 `real-report-2026-12-10.md` 与 `web-real-task.png` 使用。

## 1. 运行命令

```powershell
$env:AGENTOS_USE_ARXIV = "1"
python -m cli submit "抓取 arXiv cs.CR 最新论文（最多 5 篇），读取论文池并筛选 2 篇，然后用 write_brief 生成 Markdown 日报到 ./workspace/reports/<今天日期>.md。请按 fetch_papers -> get_pool -> save_draft -> write_brief 的顺序调用工具，日期用 YYYY-MM-DD 格式。"
```

## 2. 任务结果（TaskResult）

```json
{
  "task_id": "358296b17e874509b4fdadeef19c68d7",
  "status": "done",
  "answer": "任务已按 fetch_papers → get_pool → save_draft → write_brief 的顺序完成，并已回读文件确认落盘。\n\n## 执行结果\n\n| 步骤 | 工具 | 结果 |\n|---|---|---|\n| 1 | `fetch_papers` | 抓取 arXiv `cat:cs.CR` 最新论文，上限 5 篇 |\n| 2 | `get_pool` | 论文池返回 5 篇（均为 2026-12-10 发布） |\n| 3 | `save_draft` | 筛选并保存 2 篇（`count: 2`） |\n| 4 | `write_brief` | 写入 `workspace/reports/2026-12-10.md`，4759 字节 |\n| 5 | `read_file` | 回读校验正文完整、无截断 |\n\n## 精选的 2 篇\n\n1. **Towards a Zero-Trust Communication Plane for Networked LLM Agent Systems**（2612.17184v1）\n   提出 AGENTGUARD 零信任通信平面：以带类型通信图中介每条跨智能体消息，传播 provenance / 敏感度 / 能力 / 语义污点标签，贝叶斯收紧污点；证明放置问题 NP-hard、遏制目标单调次模，贪心得 (1−1/e) 保证；个位数毫秒额外延迟。\n\n2. **An Autonomous AI Agent for Validating External Attack-Surface Exploitability**（2612.17044v1）\n   固定七阶段流水线在单授权目标上从扫描推进到经验证立足点，LLM 只做既有 exploit 的挑选与参数化、模型自撰代码不触达目标；基线 17/25、公开靶场 12/14，自建目标覆盖率 33%→80%，零误报。\n\n**筛选逻辑**：当日 5 篇中有 3 篇集中在入侵检测 / 数据集构建（SGT-CD-IDS-FI_V2、HERA 泛化评估、CAST），主题高度同质；因此改选两篇方向差异化的智能体安全工作，其余 3 篇以索引表形式保留在简报末尾，并附了一条趋势观察（智能体安全正从「模型层」转向「通信层 / 编排层」）。\n\n未触发的操作：`send_email`（需人工确认）与 `delete_data` 均未调用——目标中不包含发送或删除需求。如需把这份简报寄出，告诉我收件人即可。",
  "steps": 6,
  "usage": {
    "completion": 3490,
    "prompt": 36895,
    "total": 40385
  },
  "error": null
}
```

## 3. 工具调用链（tool.call 事件）

| # | 工具 | 参数摘要 |
|---|---|---|
| 1 | `fetch_papers` | `{"query": "cat:cs.CR", "limit": 5}` |
| 2 | `get_pool` | `{"limit": 10}` |
| 3 | `save_draft` | `{"papers": 
[{"id": "2612.17184v1", "title": "Towards a Zero-Trust Communication Plane for` |
| 4 | `write_brief` | `{"date": "2026-12-10", "content": "# arXiv cs.CR 每日简报 · 2026-12-10\n\n> 抓取范围：arXiv `cat:cs` |
| 5 | `read_file` | `{"path": "workspace/reports/2026-12-10.md"}` |

## 4. 权限审计（audit_log）

| 工具 | 决策 | 原因 |
|---|---|---|
| `fetch_papers` | allow | allowed |
| `get_pool` | allow | allowed |
| `save_draft` | allow | allowed |
| `write_brief` | allow | allowed |
| `read_file` | allow | allowed |

## 5. 产物

- `workspace/reports/2026-12-10.md`：4827 字节，68 行
- 日报正文副本：`docs/evidence/real-report-2026-12-10.md`

### 日报开头

```markdown
# arXiv cs.CR 每日简报 · 2026-12-10

> 抓取范围：arXiv `cat:cs.CR` 最新论文 5 篇 → 精选 2 篇
> 精选标准：避开当日同质化的「IDS / 检测数据集」主题，优先选取 LLM 智能体安全与攻击面自动化验证两个差异化方向。

---

## 精选论文

### 1. Towards a Zero-Trust Communication Plane for Networked LLM Agent Systems
- **作者**：Md Tahmid Rashid, Md Jawad Siddique
- **分类**：cs.NI, cs.CR ｜ **发布**：2026-12-10
```
