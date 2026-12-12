# Mini AgentOS — PPT 个人部分素材稿（交互 / 安全模块：PPT-3 / PPT-9 / PPT-10 / PPT-11）

> 说明：按分工要求，本稿只交付 **文字内容 + 配图路径 + 演讲口播要点**；全册版式统一与串联由 PPT 串联负责人在收齐四人素材后处理。
> 素材基线：`main` 分支，`pytest -q` = **124 passed**。
> 成稿：`docs/ppt/MiniAgentOS-web-permission-PPT3-9-10-11.pptx`（4 页、16:9、可编辑，含演讲备注；构建脚本 `scripts/build_ppt_web_permission.py`）。

---

## PPT-3：系统架构

- **配图**：`docs/figures/fig5-arch.png`（FIG-5 分层架构）
- **核心主旨**：把操作系统"进程 / 内存 / 系统调用 / 访问控制 / IPC"这组概念，映射成 Agent 运行管理的 9 个内核模块；上层是论文跟踪应用，下层是 SQLite 与外部服务。

### 页面要点

1. **四层结构**（自上而下）
   - **交互层**：CLI（submit / status / confirm / resume）、Web UI（四视图 + 人工确认）、只读面板、守护进程（cron 调度）。
   - **应用层**：Collector → Reader → Writer 三个角色，通过 `SharedState` 的 `papers / draft` 传递语义对象。
   - **内核层（9 大模块）**：Agent Runtime、Scheduler、IPC、Capability Registry、Tool Runtime、Permission Engine、StateStore、Memory、ModelConfig；EventBus 横切全部模块。
   - **基础层**：SQLite（WAL；7 张核心表 + `events`）、`workspace/reports` 文件系统、LLM API / arXiv（可离线降级）。
2. **边界清晰**：应用层只通过 Runtime 提交任务；权限与工具解耦，所有工具调用统一走 Tool Runtime；事件与审计统一走 EventBus。
3. **可替换性**：模型是 OpenAI-compatible 的 `LLMClient`；记忆后端 4 种可插拔；Web 面板复用同一 `build_system`，不另建一套状态。

### 演讲提示（30 秒）
> “这张图是我们的分层架构。最上面是用户和 Agent 接触的接口，中间是九个内核模块，下面落 SQLite 和外部服务。你可以把它和传统 OS 对照着看：Runtime 相当于进程执行，Scheduler 相当于 CPU 调度，Memory 相当于内存管理，Tool Runtime 相当于系统调用，Permission 相当于访问控制，IPC 就是进程间通信。我们的目标不是做一个更聪明的模型，而是把 Agent 运行所需的基础设施收口成一层内核。”

---

## PPT-9：工具调用中间件（四步）

- **配图**：`docs/figures/fig7-permission.png`（四步链路中的 ② 权限环节展开）+ REC-5 截图（`invalid_args`）
- **核心主旨**：模型输出的 `tool_calls` 是**未经校验的原始 JSON**；Tool Runtime 用固定的四步链路把它变成一次安全、可观测、可审计的真实调用。

### 页面要点

1. **固定四步（契约级）**
   - **① 参数校验**：`registry.get(name)` → `args_model.model_validate_json(arguments)`；失败返回 `invalid_args`，**不产生副作用**；工具不存在返回 `unknown_tool`。
   - **② 权限检查**：`PermissionEngine.check(tool, args, state)` → `ALLOW / CONFIRM / DENY`。
   - **③ 调用工具**：`await tool(**args.model_dump())`；工具抛错统一转 `tool_error`。
   - **④ 结果标准化**：包装成 `Observation(kind=tool_result | error | denied | pending)`，回填状态。
2. **单一来源**：模型的 tool schema 由同一个 `args_model.model_json_schema()` 导出（`CapabilityRegistry.openai_schemas()`），保证“模型看到的参数定义 == 运行时校验的模型”。
3. **短路语义**：一次返回多个 call 时按顺序执行；遇到 `pending` 立即停止后续 call，避免批量越权。
4. **错误码**：`unknown_tool` / `invalid_args` / `denied` / `pending` / `tool_error`，每一种都能在事件流中定位。

### 演讲提示（30 秒）
> “模型说‘我要调用 send_email’，这句话本身只是字符串，不能直接信。我们的中间件先按同一个 schema 校验参数，再问权限引擎，通过了才真正执行，最后把结果标准化成 Observation。参数错、工具不存在、越权、需要人工确认，这四种情况都在调用之前被分流，工具不会带着非法参数跑起来。”

---

## PPT-10：权限三态 + 审计

- **配图**：`docs/figures/fig7-permission.png`（FIG-7 三态流程）+ REC-3 / REC-4 / REC-5 截图
- **核心主旨**：Agent 的权限不是“文件读写位”，而是**行为级**的 Allow / Confirm / Deny；危险动作可以挂起等人，所有决策可审计。

### 页面要点

1. **判定顺序（从高到低）**
   1. `deny_actions`（如 `delete_data`）→ **DENY**
   2. `confirm_actions`（如 `send_email`）→ **CONFIRM**
   3. 文件类工具按**实际落盘路径**判定：`workspace_allowlist` 外 → DENY
   4. 网络类工具按域名白名单（支持子域，拒绝 `evilarxiv.org` 这类伪装）
   5. 工具自身 `permission` 声明
   6. 其余 → ALLOW
2. **CONFIRM 挂起与恢复**：写 `pending_confirm` + 状态 `WAITING_CONFIRM` 落库；人工 `approve` 后**只执行一次**（重复批准幂等）；`reject` → `FAILED(confirm_rejected)`，无副作用。
3. **审计**：每次判定写 `audit_log(tool, args, decision, reason, ts)` 并发 `permission.decision` 事件；approve / reject 也会留痕。
4. **实测证据**：REC-3 白名单内 `ALLOW`、越权写与删除 `DENY` 且文件/副作用为 0；REC-4 挂起 → 批准 `done`（重复批准仍 `done`）→ 拒绝 `failed`；REC-5 四类非法参数全部在权限之前被拦下。

### 演讲提示（30 秒）
> “权限三态不是三个布尔量，而是一条有优先级的判定流水线：先看明确禁止的，再看需要人工确认的，然后才看路径和域名白名单。需要确认的动作会挂起落库，进程重启也不丢；批准只执行一次，拒绝不留副作用。每一次判断都进审计表，所以事后可以回答‘谁在什么时候允许了什么’。”

---

## PPT-11：Web UI 四视图 + 人工确认

- **配图**：REC-6 截图（四视图总览 + waiting_confirm 任务 + 点击 Approve 后的 `done` 与审计行）
- **核心主旨**：把内核的事件流与审计数据直接暴露成本地 Web 控制台；看得到、点得动，但只有人工确认这一个写操作。

### 页面要点

1. **一个命令启动**：`python -m cli web --port 8000`（首次安装 `pip install -e ".[web]"`）；FastAPI + uvicorn，默认只监听 `127.0.0.1`。
2. **四视图（对应 docs/05）**
   - 任务队列与调度：状态徽标、`profile`、`depends_on`、最近快照 step；
   - 执行轨迹：按 step 展示 `task.started / model.called / tool.call / permission.decision / task.waiting_confirm`；
   - 工具与权限决策：审计表（时间 / 工具 / 决策 / 原因 / 参数）；
   - 快照：已保存步次与最近快照。
3. **确认交互**：`waiting_confirm` 任务显示 **Approve / Reject**；按钮调用 `POST /api/tasks/{id}/confirm` → `runtime.resume`，与 CLI 完全等价。
4. **工程细节**：前端单页原生 fetch，2 秒轮询，无构建、无 CDN；只读路径直接查 SQLite，确认操作复用任务级锁；文本面板 `python -m cli panel` 保留为无浏览器兜底。

### 演讲提示（30 秒）
> “内核把每一步都写成了事件和审计，Web 控制台只是这层数据的另一种呈现。左边选任务，右边看轨迹、权限决策和快照；遇到 waiting_confirm，直接点 Approve，走的是和命令行完全相同的 resume 接口。它默认只监听本机，前端也没有构建链，答辩现场一条命令就能起来。”

---

## 使用与排期提示

- 四页共 4 张素材：FIG-5、FIG-7（PPT-9/10 复用）、FIG-6（若 PPT-9 想强调四步循环，可由统稿人从执行模块负责人负责的 PPT-4 借用）、REC-3/4/5/6 截图。
- 截图建议在 REC 操作卡执行时同步截取，统一窗口尺寸与深色终端主题，避免 PPT 内风格跳变。
- 本稿不含排版；标题层级、页码、字体与配色由 PPT 串联负责人统一。
