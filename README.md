# Mini AgentOS

面向课程 AgentOS/AIOS 大作业的轻量 Agent 运行内核：SQLite 状态与快照、工具注册与权限、三层记忆、调度、IPC 和论文跟踪演示。

## Setup（Windows）

```powershell
# 1. 创建并激活项目虚拟环境（系统默认 python 可能属于别的工具链）
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # PowerShell；若被策略拦截：Set-ExecutionPolicy -Scope Process Bypass
# CMD:      .venv\Scripts\activate.bat
# Git Bash: source .venv/Scripts/activate

# 2. 安装依赖并跑测试
python -m pip install -e ".[dev]"
python -m pytest -q
```

激活后 `python` 即指向 `.venv`；用 `python -c "import sys; print(sys.executable)"` 可确认（应输出仓库下的 `.venv\Scripts\python.exe`）。不想激活也可以直接写 `.\.venv\Scripts\python.exe -m ...`。

VS Code 打开本仓库会按 `.vscode/settings.json` 自动选用该解释器，`.vscode/launch.json` 里预置了 `run-demo` 和 `pytest` 两个调试配置。

CLI、面板、实验入口会自动把工作目录切到仓库根，因此 `python -m cli ...` 无论在哪个目录执行，`./data`、`./workspace` 都锚定到仓库根（`config.yaml`、`.env` 也按仓库根查找）。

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
python -m cli web --port 8000
```

## Web 面板（可选）

```powershell
python -m pip install -e ".[web]"
python -m cli web --port 8000        # http://127.0.0.1:8000
```

四视图（任务队列 / 执行轨迹 / 权限决策 / 快照）每 2 秒自动刷新；状态为 `waiting_confirm` 的任务可直接在页面 approve / reject。
不想调用真实模型时加 `--offline`。

对照实验：`python -m experiments.run --samples 20 --output experiments/results.csv`。

架构、接口契约、团队分工、测试方案和答辩演示说明见 [docs/README.md](docs/README.md)。
