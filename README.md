# Mini AgentOS

面向课程 AgentOS/AIOS 大作业的轻量 Agent 运行内核：SQLite 状态与快照、工具注册与权限、三层记忆、调度、IPC 和论文跟踪演示。

## Setup

```powershell
python -m pip install -e ".[dev]"
python -m pytest -q
```

配置真实 OpenAI-compatible 模型时，复制 `.env.example` 为 `.env` 并填写 `LLM_BASE_URL`、`LLM_API_KEY`、`LLM_MODEL_NAME`。请勿提交 `.env`。
SQLite 数据库默认写入 `./data/agentos.db`；在 Windows 通过 `\\wsl.localhost` 访问 WSL 工作区时，可用 `AGENTOS_DB_PATH` 将数据库放到本机文件系统，避免网络文件系统的 SQLite 锁限制。

## Run the offline demo

```powershell
python -m cli run-demo
```

演示默认使用内置论文 fixture 和确定性模型脚本，无需网络或 API Key。它会串联 Collector、Reader、Writer，并在 `workspace/reports/` 生成 Markdown 简报。

## CLI

```powershell
python -m cli run-daemon
python -m cli submit "整理今天的论文"
python -m cli status
python -m cli panel
python -m cli resume <task-id>
python -m cli confirm <task-id> approve
```

对照实验：`python -m experiments.run --samples 20 --output experiments/results.csv`。

架构、接口契约、团队分工、测试方案和答辩演示说明见 [docs/README.md](docs/README.md)。
