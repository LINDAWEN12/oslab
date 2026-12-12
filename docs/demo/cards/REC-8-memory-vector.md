# 录屏操作卡 REC-8（可选）：向量记忆真模型冒烟验证

- **提供人**：陈
- **录制人**：郭（可选片段；其输出截图同步用于 **PPT-6**）
- **对应 PPT 页**：PPT-6（记忆机制：三层 + 4 后端）
- **建议时长**：20–30 秒（或直接截取终端 6/6 PASS 静态帧）
- **核心证明点**：长期记忆默认零依赖 `fulltext`，可一行配置切到 `vector`（真实 `sentence-transformers` 多语模型），支持中英混写语义召回、空查询防护、SQLite 持久化重启恢复以及异常自动降级到全文。

---

## 1. 录前准备（一次性下载模型，之后可离线复现）

若本机尚未安装向量依赖与模型，先执行（详见 `docs/06-演示-runbook-实验-追溯-答辩.md` §2.3）：

```powershell
python -m pip install -e ".[memory-vector]"
python -m pip install "huggingface_hub>=1.5,<2.0"
# 网络受限时可设镜像：$env:HF_ENDPOINT = "https://hf-mirror.com"
python -c "from huggingface_hub import snapshot_download; print(snapshot_download('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', allow_patterns=['*.json','*.txt','*.model','sentencepiece*','tokenizer*','*.safetensors']))"
```

---

## 2. 录屏命令与预期画面

执行命令：

```powershell
python scripts/smoke_memory_vector.py
```

**预期输出（目标 `6/6 PASS`，请完整截屏留存给 PPT-6）**：

```text
=== 分工 B 真模型联调冒烟 ===
[PASS] model_load: 模型加载成功，向量维度=384
[PASS] semantic_recall_zh: query='如何防止 prompt injection 提示词注入' -> 排序=['inj', ...]（期望 inj 居首）
[PASS] semantic_recall_email: query='发邮件通知' -> ['mail', ...]
[PASS] empty_query: search('')=0 search('   ')=0
[PASS] restart_recovery: 重启后 search -> ['p1', ...]（期望包含 p1，来自 StateStore 重新编码）
[PASS] graceful_degrade: is_degraded=True hits=['d1']
--- 6/6 PASS ---
```

---

## 3. 无模型环境兜底方案

若录屏机未安装 `sentence-transformers`，直接运行契约测试证明 4 种后端（`memory` / `fulltext` / `vector` / `fts`）与降级逻辑全绿：

```powershell
python -m pytest tests/contract/test_memory.py -v
```

> 说明：退出码 `2` 表示缺 `sentence-transformers`，运行时会自动平滑降级到 `fulltext`，不会导致主流程报错。
