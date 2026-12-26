# 2026-12-26（W8 周六）面试话术：为何选 LangGraph / MCP vs 传统 function call / RAG 如何优化召回

## 0. 今天的计划原文

今天 Windows 桌面在线，直接读 `C:\Users\Ma\Desktop\机器人\制定八周学习计划_2026-11-07_20-15.md` 第 129–146 行 W8 段落核对：

| 日期 | 待办 |
|---|---|
| 周一 12/21 | 整理目录结构：src/ tests/ docs/ docker/；补单元测试 |
| 周二 12/22 | 写中英文 README：项目简介、架构图、技术栈、快速开始、Demo |
| 周三 12/23 | 加 MIT License、.gitignore、requirements、清理 commit |
| 周四 12/24 | 写第三篇博客《用 Cursor 从零开发多智能体销售系统》 |
| 周五 12/25 | 简历项目栏撰写（对照 JD 逐条映射） |
| **周六 12/26** | **准备面试话术：为何选 LangGraph？MCP vs 传统 function call？RAG 如何优化召回？** ← 本笔记 |
| 周日 12/27 | 正式将项目设为 Public、投出实习申请（含旺小宝同类岗位） |

W8 检查点（1/1 前）：GitHub 项目 Public 发布，README/Demo/架构图/License 齐全 / 3 篇技术博客链接挂进 README / 简历完成，每条招聘要求都有对应证明。

**与往日的差别**：今天没有编码待办，交付物是文字材料（面试话术三题），按步骤 4 入库到仓库 `interview/` 并写当日笔记。

## 1. 今日学习要点（三题各自的答法骨架）

- **统一结构**：先纠偏（这题的前提对不对）→ 30 秒版 → 对比 / 原理 → 我的项目证据（文件、常量、实测数字）→ 我踩过的坑 → 追问 → 底线（哪些话不能说）。每题都先把「我做过什么」说清，再讲「我知道但没做」。
- **题一「为何选 LangGraph」**：不是因为它火，是手写 ReAct（W3 `min_agent.py`）之后遇到三个需求——多轮状态按 `thread_id` 持久化、按意图条件路由、下单前人工确认可中断可恢复。LangGraph 用 State / Node / 条件边把流程显式化，`MemorySaver` 存快照，`interrupt()` + `Command(resume=...)` 做 HITL。两个关键点：① 默认 reducer 是覆盖合并，每轮 invoke 只能传 `user_input`，`history / turns` 由节点从快照累积、`steps / llm_calls` 要在首节点清零；② 官方文档写明 `interrupt()` 恢复时节点从函数开头重跑、暂停前的副作用会再执行，所以 `interrupt` 之前不能有副作用——`confirm_node` 只拼 summary，`create_order` 放 `approved_node`。
- **题二「MCP vs 传统 function call」**：先纠偏——不在同一层，不是替代关系。Function calling 是模型侧「表达要调哪个工具、传什么参数」；MCP 是工具侧的开放协议（Host / Client / Server；JSON-RPC 2.0；Server 原语 Tools / Resources / Prompts；传输 stdio / Streamable HTTP；`list_tools` 动态发现 + `call_tool`）。项目里 W3 是进程内 `TOOL_REGISTRY`（`calculator` AST 白名单、`get_current_time`），W4 把 SQLite 订单库包成 `MCPServer("order-db")` 再经 `mcp_db_tool.py` 桥接回注册表，ReAct 循环无感知；Resource / Prompt 是 function call 表达不了的能力。**如实边界**：仓库里的 function calling 是 ReAct 文本协议（解析 `Action / Action Input`），`chat_with_llm` 没接原生 `tools` 字段；MCP 桥接的同步 / 异步用 `_run_async` 兜、每次调用新建 Client 会话、桥接参数 schema 手写。
- **题三「RAG 如何优化召回」**：先拆环节（切块 / 查询 / 召回 / 重排 / 阈值 / 评估）再对症。项目做过的六件事：分节硬切（`section-v2`，core 22→16 块、全库 39→33 块，「售后质保」top1 从错位 `#10` 0.512 变正确 `#7` 0.527）、重排 0.6 向量 + 0.4 覆盖度、`min_score=0.15` + 未命中不调 LLM（`llm_calls==0`）、sha256 指纹增量索引、PDF 康熙部首归一（1238 字符 109 个→0）、GraphRAG 对照（0.45 / 0.25 / 0.30）。没做但知道方向的：query 改写 / 多查询 / HyDE、BM25 + 向量混合检索、交叉编码器 rerank、MMR（试过 `lam=0.7` 误伤选购问题，没上线）、标注集与 Recall@k / MRR / NDCG、RAGAS。
- **红线**：不写 / 不说 Docker 实跑、生产部署、官方 CrewAI / LangChain Agent、Milvus / FAISS / pgvector、RAGAS、A2A、Cursor 实操、「独立开发过多智能体销售系统」。被问住就答「这块我没实际做过，我的理解是…」。

## 2. 今天交付了什么

| 位置 | 变更 |
|---|---|
| `interview/interview-qa.md` | **新增**（199 行）。速答卡 + 三题正文：每题「30 秒版 / 对比表 / 项目证据 / 踩坑 / 追问与答 / 底线别这样说」；文末「通用红线 + 开讲前可复跑命令 + 参考资料链接」。 |
| `README.md` | 阶段进度 W8 行与目录结构加 `interview/`；W8 进度补 12/26 条目；检查点对照标题日期改 12/26（状态不变）。 |
| `README_EN.md` | 同步：Repository layout 与 W8 行加 `interview/`、notes 范围改到 2026-12-26、Progress 补 2026-12-26 条目。 |
| `notes/2026-12-26_interview-talking-points.md` | 本笔记。 |

未改任何代码、测试、依赖与既有业务文档。

## 3. 面试文档里的说法与仓库证据对照

| 话术里的说法 | 仓库证据（今天核过） |
|---|---|
| 客服工作流 10 节点 / 3 处条件边 / 13 例断言；`interrupt()` + `Command(resume=...)`；中断期间 `decision / reply` 未落盘 | `src/langgraph_customer_service.py`：`_build_nodes` 返回 10 个节点；`add_conditional_edges` 3 处（normalize / classify / confirm_node）；`_self_check` 13 例（今天复跑 exit 0） |
| 默认 reducer 覆盖合并；每轮只传 `user_input`；t1 三轮 `turns=3`、`history` 6 条 | 该文件 docstring 第 44–49 行 + 第 580–582 行 `invoke({"user_input": ...})` + 自测断言第 676–678 行 |
| RAG 服务检索 / 生成拆两节点；未命中 `llm_calls==0`；14 例断言；t1 两轮 `turns=2`、`history` 4 条 | `src/langgraph_rag_service.py` 第 297–322 行（retrieve_node）、461–463 行（route_retrieve）、`_self_check` 第 710–716 行；今天复跑 exit 0 |
| `RagDeps(top_k=6, top_n=3, max_chars=600, min_score=0.15)`；`CHUNKER_VERSION='section-v2'`；`HashingEmbedder` 256 维；DashScope 1024 维 `max_batch=10`；`rerank(alpha=0.6)`；`RetryPolicy(attempts=3, base_delay=0.5, max_delay=4.0)` | `src/langgraph_rag_service.py` 第 204–207 行；`src/rag_retriever.py` 第 61 / 223 / 250 / 425 / 84–86 行 |
| 分节切块前后对比（0.512→0.527、0.538→0.605、0.572→0.647；core 22→16、全库 39→33） | `notes/2026-12-19_section-aware-chunking.md` 第三节对照表（今天未重跑旧切法，引用当时实测） |
| PDF 康熙部首 1238 字符 109 个 → 0 | `src/rag_retriever.py` `_normalize_pdf_text` docstring 第 642–651 行（12/14 实测） |
| GraphRAG 25 实体 / 26 关系，权重 0.45 / 0.25 / 0.30，`MIN_SCORE=0.30`；内胆包 0.222→0.372、机械键盘 0.303→0.438 | `src/graphrag_min_demo.py` 第 44–56 行；`notes/2026-12-19_section-aware-chunking.md` 第二、五节 |
| MCP：`MCPServer("order-db")` 2 个工具、`?` 参数化；knowledge Server 2 Resource + 2 Prompt；3 个端口 8767 / 8768 / 8769；SDK `mcp` 2.3.0 | `src/mcp_order_server.py` 第 40 / 100–160 行；`src/mcp_knowledge_server.py` 第 44–90 行；`requirements.txt` |
| `tools.py` 仅 `calculator`（AST 白名单）与 `get_current_time`；原生 `tools` 参数未接入 | `src/tools.py` 第 133–155 行；`grep -nE 'tool_calls\|"tools"\|tools=' src/chat_with_llm.py src/min_agent.py` 无匹配 |
| 多智能体越权拦截、评审返工 `max_reworks=1` | `src/crew_agent_tooluse.py` 第 80–90 行（blocked）+ 6 例自测；`src/crew_review_rework.py` 第 138 行 |

## 4. 验证

- `python -m pytest tests -q` → **72 passed**（3.72s）。
- 三题对应的离线脚本逐个复跑，全部 exit 0：`langgraph_customer_service.py`、`langgraph_rag_service.py`、`rag_retriever.py`、`mcp_db_tool.py`、`mcp_client.py`、`crew_agent_tooluse.py`、`crew_review_rework.py`、`crew_min_crew.py`；`graphrag_min_demo.py --compare` exit 0。
- 文档里的常量、行号逐条对照源码 / 12/19、12/10 笔记核对；没有新增数字。

## 5. 没验证 / 没做的

- 没有真人模拟面试或计时演练，文档只是自备话术；实际面试效果未验证。
- 外部参考资料（MCP 官方架构与规范、LangGraph Checkpointers / Interrupts、AWS RAG 排障博客）只读了搜索摘要，没逐页通读；链接未在浏览器里逐条点开确认可访问。
- 「RAG 真实 key 路径只在 W6 跑过一次单条问答」来自 `notes/2026-12-10_rag-retrieval.md`，云主机没有密钥，今天没有重跑真实路径。
- MCP Inspector 截图仍在 Windows 本机、未入库；今天没有重新连 Inspector。
- 12/19 的切块前后对比数字是当时实测，今天没重跑旧线性切块。
- W8 检查点（周六）状态不变，三项仍为 `[~]`：① Public + README/Demo/架构图/License（Demo 无录屏 / GIF）；② 博客链接挂 README（4 篇草稿未发平台）；③ 简历（真实目标 JD 未拿到，教育经历 / 联系方式占位待补）。

## 6. 留给后面

- 周日 12/27：确认项目 Public、投出实习申请（含旺小宝同类岗位）、对照 W8 检查点做最终核对（检查点不过按计划顺延）。
- 拿到真实 JD 后：把 `resume/jd-mapping.md` 的要求列换成原句重核；面试前可按 JD 把 `interview/interview-qa.md` 的「项目证据」再对一遍。
- 可选：在有密钥的机器上补跑一次真实 LLM 的 LangGraph 客服工作流；录一段 Demo GIF 补检查点①。
