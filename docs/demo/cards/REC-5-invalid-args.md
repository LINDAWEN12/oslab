# 录屏操作卡 REC-5：参数校验（非法参数 → invalid_args / unknown_tool）

- **提供人**：交互 / 安全模块负责人
- **录制人**：录屏负责人
- **对应 PPT 页**：PPT-9（工具调用中间件）、PPT-10（权限三态 + 审计）
- **建议时长**：30–45 秒
- **核心证明点**：Tool Runtime 在**权限判定之前**用 Pydantic 模型校验参数；非法类型、缺字段、路径穿越、未知工具一律在“调用前”失败，`error_code` 明确，且不产生副作用。

---

## 1. 录前准备

1. 仓库根目录 + 虚拟环境；字体 14–16pt。
2. 无需清库，脚本每次使用独立 `task_id`。

---

## 2. 录屏流程

### 步骤 A：四类非法调用一次展示

```powershell
python scripts/demo_permissions.py --scenario invalid
```

**预期输出**：

```text
====================================================================
REC-5  参数校验（非法参数 -> error_code=invalid_args / unknown_tool，不产生副作用）
====================================================================
  [1] read_file   path 类型错误                -> kind=error        error_code=invalid_args
  [2] read_file   缺少必填字段 path             -> kind=error        error_code=invalid_args
  [3] write_brief date 非法（路径穿越）          -> kind=error        error_code=invalid_args
  [4] rm_rf       工具不存在                    -> kind=error        error_code=unknown_tool

[校验] 越权文件 ../evil.md 是否被创建: False（期望 False）
```

**旁白要点**：
- “第 1、2 条是模型常见的参数错误：类型不对或漏字段，`model_validate_json` 直接失败，返回 `invalid_args`。”
- “第 3 条伪装成合法工具：`write_brief` 的 `date` 只接受 `YYYY-MM-DD`，`../../evil` 在参数层就被拦住，根本不会进入落盘逻辑。”
- “第 4 条是模型幻觉出的工具名，注册表查不到，返回 `unknown_tool`。”
- “四条都没有副作用：校验失败发生在权限检查与工具执行之前，这也是我们把它放在四步链路第一步的原因。”

### 步骤 B（可选）：契约测试作为静态证据

```powershell
python -m pytest tests/contract/test_tool_runtime.py -v
```

预期 13 项全部 PASSED（未知工具、非法参数、顺序执行、pending 短路、confirm 挂起等）。

---

## 3. 录屏与答辩防踩坑提示

- **校验失败不会写审计**（`audit_log` 只记录权限决策）——这不是漏记：参数不合法时根本不存在“权限判定”。若被问到，指 `tool.call` 事件仍然会发出（校验前记录），`tool.result` 的 `ok=false, error_code=invalid_args` 也在事件流中。
- `write_brief` 的日期约束同时由参数模型（格式）和权限层（实际落盘路径）双重保护；答辩演示说“双重校验”即可。
- 本片段与 REC-3 可以合并录制：先 deny、再 invalid，形成“权限拒绝 / 参数拒绝”的对照。
