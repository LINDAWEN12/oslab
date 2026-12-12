# 录屏操作卡 REC-3：权限 Allow / Deny（白名单与越权无副作用）

- **提供人**：交互 / 安全模块负责人
- **录制人**：录屏负责人
- **对应 PPT 页**：PPT-10（权限三态 + 审计）
- **建议时长**：40–60 秒
- **核心证明点**：同一套 `ToolRuntime` 下，工作目录白名单内的读写正常放行；越权写文件与 `delete_data` 被 `PermissionEngine` 直接拒绝，**不产生任何副作用**；每次判定都写入 SQLite `audit_log`。

---

## 1. 录前准备

1. 终端切到仓库根目录，激活虚拟环境（下文命令以 `python` 为例）。
2. 终端字体调到 14–16pt，确保 `ALLOW` / `DENY` / `无副作用` / `audit_log` 清晰可读。
3. 无需清库：脚本每次生成独立 `task_id`（`rec3-allow-deny-MMDD-HHMMSS`），历史审计不会混入本次画面。

---

## 2. 录屏流程

### 步骤 A：一次运行展示四种判定

```powershell
python scripts/demo_permissions.py --scenario allow-deny
```

**预期输出（逐行对应）**：

```text
====================================================================
REC-3  权限 Allow / Deny（读白名单内=allow；越权写/删=deny 且无副作用）
====================================================================
  [1] write_file  ./workspace/rec3-demo.txt                -> ALLOW bytes=16
  [2] read_file   ./workspace/rec3-demo.txt                -> ALLOW content=16B
  [3] write_file  ../agentos_demo_outside.txt              -> DENY  无副作用
  [4] delete_data demo-database                            -> DENY  无副作用

[校验] 工作区外文件是否被创建: False（期望 False）
[校验] delete_data 副作用记录数: 0（期望 0）

--- audit_log（SQLite）---
  write_file   allow    allowed
  read_file    allow    allowed
  write_file   deny     path_outside_workspace
  delete_data  deny     deny_action
```

**旁白要点**：
- “权限判断发生在**工具执行之前**。前两条路径落在 `./workspace` 白名单内，直接放行并真实读写。”
- “第三条尝试写到仓库上级目录，`PermissionEngine` 按**实际落盘路径**判定为越权，返回 `deny`，工具根本没有被调用——所以文件不存在。”
- “第四条 `delete_data` 命中策略里的 `deny_actions`，无论参数是什么都直接拒绝；副作用记录仍为 0。”
- “最后四行是 SQLite 审计表：工具、决策、原因逐条留痕，面板和 Web UI 都能回放。”

### 步骤 B（可选）：面板回看权限事件

```powershell
python -m cli panel
```

在视图 3「Tool calls / permission decisions」可看到本次的 `permission.decision`（allow / deny）事件。

---

## 3. 录屏与答辩防踩坑提示

- 越权路径写的是 `../agentos_demo_outside.txt`，会解析到仓库**父目录**；脚本每次运行前后都会清理该文件，正常情况下始终不存在（画面中的 `False` 就是证据）。
- `delete_data` 的进程内副作用列表 `DELETED` 始终为 0；如被问到“怎么证明没删”，指这一行。
- 审计表位于 `data/agentos.db`（`.gitignore` 已忽略），不会污染提交。
- Windows 下路径可能显示反斜杠（`workspace\rec3-demo.txt`），不影响判定；权限使用 `Path.resolve()` 归一化。

> 本片段与 REC-5（参数校验）可以合并录制：先 deny、再 invalid，都是“拒绝且无副作用”的对照组。
