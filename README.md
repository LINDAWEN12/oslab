# Mini AgentOS

面向课程 AgentOS / AIOS 大作业的轻量 Agent 运行内核：SQLite 状态与增量快照、工具注册与参数校验、三态权限与审计、三层记忆、任务调度、IPC，以及论文跟踪演示与 Web 控制台。

开发验证基线：`python -m pytest -q` → **124 passed**；安装以 `requirements.lock` 为准，保证各机可复现。

## 快速开始

```powershell
# 1. 安装依赖（锁定版本）
python -m pip install -r requirements.lock
python -m pip install -e . --no-deps

# 2. 测试与离线演示
python -m pytest -q          # 124 passed
python -m cli run-demo       # Collector → Reader → Writer，生成 workspace/reports/YYYY-MM-DD.md

# 3. Web 控制台（四视图 + 人工确认；默认仅监听本机）
python -m cli web --port 8000 --offline
```

真实模型 / 真实 arXiv：`python -m cli llm-check --tools`；`python -m experiments.run --samples 5 --source arxiv`。更多命令见 `docs/06-演示-runbook-实验-追溯-答辩.md`。

## 材料索引

### 1. 功能设计

| 文档 | 内容 |
|---|---|
| `docs/MiniAgentOS设计文档.md` | 设计目标、OS 概念映射、9 大模块设计、演示应用、非功能设计 |
| `docs/01-API-Contract.md` | 冻结的接口契约 v1.0：类型、模块签名、四步链路、CONFIRM 挂起与恢复 |
| `docs/10-最终报告.md` §2 | 系统架构与模块映射（FIG-5 / FIG-6） |
| `docs/06-演示-runbook-实验-追溯-答辩.md` | 演示场景、对照实验设计、需求—模块—代码追溯矩阵 |
| `docs/08-AI增强路线分工.md` | 真实模型/arXiv、向量记忆、Web UI、CI 四块增强设计与验收 |

### 2. 实现细节

| 领域 | 源码 | 说明 / 测试 |
|---|---|---|
| 执行循环 | `agentos/runtime.py` | `docs/10` §3.1；`tests/test_runtime_loop.py`、`tests/e2e/` |
| 状态存储与快照 | `agentos/store.py`、`agentos/storage/` | `docs/04`、`docs/10` §3.2；`tests/contract/test_store.py` |
| 记忆机制 | `agentos/memory.py`、`agentos/memory_backends.py` | `docs/10` §3.5；`tests/contract/test_memory.py` |
| 任务调度 | `agentos/scheduler.py` | `docs/10` §3.6；`tests/contract/test_scheduler.py` |
| 协作通信 IPC | `agentos/ipc.py` | `docs/10` §3.7；`tests/contract/test_ipc.py` |
| 模型接入 | `agentos/model_config.py` | `docs/10` §3.1；`tests/contract/test_model_config.py`、`scripts/smoke_llm.py` |
| 工具中间件 | `agentos/capability.py`、`agentos/tool_runtime.py`、`agentos/tools/` | `docs/10` §3.4；`tests/contract/test_tool_runtime.py` |
| 权限三态 | `agentos/permission.py` | `docs/10` §3.3；`tests/contract/test_permission.py`、`tests/e2e/test_breakpoint.py` |
| Web UI | `panel/web.py`、`panel/static/index.html` | `docs/08` §9；`tests/contract/test_web_api.py` |
| 事件 / 配置 / CLI | `agentos/events.py`、`agentos/config.py`、`cli/main.py`、`app/` | `docs/03`、`docs/05`、`docs/10` |
| 对照实验 | `experiments/run.py`、`experiments/baseline.py`、`experiments/plot.py` | `docs/10` §4；`experiments/results*.csv`、`docs/figures/fig1~4` |

- 配置、数据模型与事件 schema：`docs/03-配置与目录与状态机.md`、`docs/04-数据模型与持久化.md`、`docs/05-事件与日志schema.md`
- 阶段实现记录：`docs/07-进度交接报告.md`
- 测试：`tests/`（契约、端到端、Web API，共 124 项）

### 3. 分工情况

| 文档 | 内容 |
|---|---|
| `docs/02-团队分工.md` | 文件级分工表、接口所有权、里程碑、契约测试归属、协作约定 |
| `docs/10-最终报告.md` 附录 B | 每位成员承担内容与主要产物 |
| `docs/11-答辩分工与提问预案.md` | 答辩讲解分工与 Q&A 口径 |
| `docs/08-AI增强路线分工.md` | 增强阶段 A/B/C/D 任务边界与验收 |
| `docs/09-距离完成还差什么.md` | 收尾阶段原子任务、逐图/逐页/逐片段分工 |
| `docs/07-进度交接报告.md` | 阶段交接记录 |

## 交付成品

- 最终报告：`docs/10-最终报告.md`（完整交付包另含 `.pdf` / `.docx`）
- 演示视频：`docs/demo/demo.mp4`（完整交付包）
- 答辩 PPT：`docs/ppt/final/`（完整交付包）
- 示意图：`docs/figures/fig1~7.png`
- 真实联调证据：`docs/evidence/`
- 录屏操作卡 / 演示脚本：`docs/demo/cards/`、`docs/demo/one-page-script.md`

## 目录结构

```text
agentos/      内核：Runtime、Scheduler、Store、Memory、IPC、ToolRuntime、Permission、ModelConfig、EventBus
app/          论文跟踪应用（Collector / Reader / Writer、离线演示模型）
cli/          命令行入口（run-demo / submit / status / confirm / resume / web / llm-check）
panel/        只读文本面板 + FastAPI Web UI（web.py、static/）
experiments/  对照实验与作图
scripts/      演示、冒烟、示意图与 PPT 构建脚本
tests/        契约测试 + 端到端测试
docs/         设计、契约、报告、PPT、演示操作卡、证据
```
