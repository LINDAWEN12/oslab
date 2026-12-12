# arXiv cs.CR 每日简报 · 2026-12-10

> 抓取范围：arXiv `cat:cs.CR` 最新论文 5 篇 → 精选 2 篇
> 精选标准：避开当日同质化的「IDS / 检测数据集」主题，优先选取 LLM 智能体安全与攻击面自动化验证两个差异化方向。

---

## 精选论文

### 1. Towards a Zero-Trust Communication Plane for Networked LLM Agent Systems
- **作者**：Md Tahmid Rashid, Md Jawad Siddique
- **分类**：cs.NI, cs.CR ｜ **发布**：2026-12-10
- **链接**：http://arxiv.org/abs/2612.17184v1

**问题**
多智能体 LLM 系统已被用于运维网络、云与边缘平台，但智能体、工具与记忆之间的通信通道**没有任何安全语义**：一条消息不记录内容来源、可触发的动作，也无法在内容被污染后加以遏制。一句精心构造的提示、一份被投毒的文档或一个被攻陷的工具，就能拿下某个智能体并像恶意软件一样在整个部署中扩散；只检查单个模型或单台主机的防御，挡不住在智能体之间横向移动的威胁。

**方法（AGENTGUARD）**
- 把部署建模为**带类型的通信图**，对路径上的每一条跨智能体消息进行中介。
- 随消息携带并跨边界传播四类标签：**来源（provenance）、敏感度、能力（capability）、语义污点**；用**贝叶斯更新**逐步收紧污点判定。
- 在算力预算与延迟上界约束下，把检测点放在**能移除最多攻击可达性**的位置。

**理论结果**
- 检测点放置问题被证明为 **NP-hard**；遏制目标函数为**单调次模**，因此贪心放置可在算力预算下给出 **(1 − 1/e)** 近似保证。
- 另给出**无 regret 的在线变体**，以及把**检测延迟与检测密度**联系起来的界。

**实验**
服务网格原型在四类攻击下显著降低攻击成功率与「传染」范围，额外延迟仅为**个位数毫秒**。

**为什么选它**：把安全语义下沉到智能体间通信层，是 LLM 多智能体系统安全的新切入点，理论保证与系统原型兼备。

---

### 2. An Autonomous AI Agent for Validating External Attack-Surface Exploitability
- **作者**：Ralph Elsaghbini, Omran Berjawi, Walid Fahs, Rida Khatoun
- **分类**：cs.CR, cs.LG ｜ **发布**：2026-12-10
- **链接**：http://arxiv.org/abs/2612.17044v1

**问题**
「哪些对外暴露的服务真的能被未认证 attacker 拿成立足点」这个防御问题，漏洞扫描器答得不好：版本号落在某 CVE 区间内，往往并不意味着眼前这个具体 build 真的可被利用。

**方法**
- 一个**自主、检索接地（retrieval-grounded）**的服务，直接验证外部可利用性。
- 输入单个**已授权**目标地址，由**固定的七阶段流水线**从扫描推进到经验证的立足点，全程**无人参与**。
- 人机边界清晰：LLM **只负责判断**——从 Metasploit、Exploit-DB 与公开 PoC 中挑选并参数化**既有 exploit**；模型自撰代码不触达目标（仅一处经审计的例外）。
- 成功判定严格：仅以**真实 shell / 会话 / 信息泄露**为准，并人工核验，报告**零误报**。

**结果**
- 固定实验基线：命中 **17/25** 个范围内 exploit；公开靶场：**12/14**。
- 在无数据污染的自建目标上，借助可迁移的、按「形状」索引的通用修复，覆盖率从 **33% 提升到 80%**。
- 配套操作台、基于缓存的可复现机制、可审计的逐次运行产物，使其可作为服务部署。

**为什么选它**：把 LLM 智能体用于**可利用性验证**而非漏洞发现，强调可控、可审计与明确的人机边界，对红队自动化与暴露面管理有直接工程价值。

---

## 当日其余 3 篇（未入选，供索引）

| ID | 标题 | 主题 |
|---|---|---|
| 2612.17175v1 | Enhanced Scalable, Generalizable, and Transferrable Cross-Domain Invariant Network Analysis and IDS Using Deep Learning | 跨域（通用 / MQTT / IIoT）入侵检测与迁移学习（DANN） |
| 2612.17143v1 | Generalizing Across Networks: Evaluating Model Transferability for Intrusion Detection | NIDS 模型跨数据集泛化能力评估，flow exporter 不一致问题 |
| 2612.17030v1 | CAST: Composable Attack Scenarios with Traceable Labels | 可组合、标签可追溯的攻击场景数据集生成框架与 PIDS 基准 |

**观察**：当日 cs.CR 新论文中，入侵检测 / 数据集构建方向密集（3/5），共同痛点是**模型跨域泛化不足**与**标签质量不可控**；与之相对，智能体安全方向开始从「模型层」转向「通信层 / 编排层」，值得持续跟踪。

---
*本简报由 Agent 自动生成，内容基于 arXiv 摘要，未对全文做验证。*
