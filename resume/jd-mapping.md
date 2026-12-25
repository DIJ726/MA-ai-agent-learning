# JD 逐条映射（简历项目栏对照，2026-12-25 · W8 周五）

## 1. 参考 JD 的来源与边界

**边界（先说清）**：手上没有本人目标岗位（如周日 12/27 要投的旺小宝同类岗位）的真实 JD 原文。下面的「要求池」来自 2026-12-25 搜索到的 6 条公开招聘信息摘要（只读了搜索摘要，未逐字打开原页面），用来归纳「AI Agent / 大模型应用开发实习生」这类岗位通常要什么，**不代表任何一家公司的原文**。拿到真实 JD 后，把第 2 节「招聘要求」列换成它的原句、保留「仓库里的证明」列逐条核对即可。

| 代号 | 岗位 | 公司 / 站点 | 发布或更新 | 链接 |
|---|---|---|---|---|
| JD-A | AI Agent 开发实习生（LLM 应用 / 生产落地方向）· 上海 | 华懋科技东阳研究院 / 猎聘 | 2026-12-22 | https://www.liepin.com/lptjob/87352483/ |
| JD-B | 智能体开发实习生（MJ004392）· 广州 | 广州广电运通信息科技 / 智联招聘 | 2026-12-09 | https://www.zhaopin.com/jobdetail/CC638065820J40879971401.htm |
| JD-C | AI 应用开发实习生（北京）-5448(J12513) | 360 集团校园招聘 | 2026-11-25 | https://360campus.zhiye.com/intern/detail?jobAdId=d21cb693-afb9-422d-85bf-c88f799c3b7e |
| JD-D | AI Agent 平台研发实习生 · 雄安 | 中雄智图（雄安）科技 / 国聘 | 更新于 2026-12-11 | https://www.iguopin.com/job/detail?id=224741911968091715 |
| JD-E | 校园招聘（AI 智能体方向） | 美图 / hr.meitu.com | 2026-05-22 | https://hr.meitu.com/jobCampus/5996c55a-6237-4732-bee0-89b8ce53bbad |
| JD-F | Java 后端 / AI Agent 开发实习生（A168671B） | 成都萌想科技 / 天府招聘云 | 2026-12-18 | https://league.rc114.com/Union/Position?jobId=554B3400-F999-4C09-A913-F61E13CCED11 |

判定口径：**✅ 有直接证明**（能打开文件 / 跑命令当场给面试官看）；**🟡 部分具备**（原理懂、有等价自研实现或只有设计，面试可讲但不能写成「熟练掌握某框架」）；**❌ 无证明**（简历不写，被问到就答「没做过」）。

## 2. 要求池 → 仓库证据 → 判定

| # | 招聘要求（归纳自 6 条 JD） | 出处 | 仓库里的证明（可复验） | 判定 |
|---|---|---|---|---|
| R1 | 熟练掌握 Python，能写可读、可测试、可维护的模块 | A / B / E / F | `src/` 26 个模块 9455 行：统一 dataclass 风格、类型注解、docstring、异常转文本兜底；`tests/` 72 例 | ✅ |
| R2 | LangGraph 图编排：状态、条件边、检查点、中断与恢复 | A / D / E / F | `src/langgraph_customer_service.py`（StateGraph、四类意图条件边、`interrupt()` 人工确认、`MemorySaver` 多轮持久化，离线 13 例）；`src/langgraph_rag_service.py`（检索独立节点 + 条件边，离线 14 组）；`src/langgraph_intent_routing.py`、`src/langgraph_min_graph.py` | ✅ |
| R3 | 工具调用 / Function Calling / ReAct / 多工具编排 | B / C / F | `src/tools.py` `TOOL_REGISTRY`（`calculator` ast 白名单求值、`get_current_time`）；`src/min_agent.py` ReAct 文本协议、`DEFAULT_MAX_STEPS=5`；`src/crew_agent_tooluse.py` 工具白名单越权拦截 + 异常兜底（离线自测） | ✅ |
| R4 | MCP：工具注册、发现、数据接入 | A / D | 官方 Python SDK 2.3.0；`src/mcp_hello_server.py`、`src/mcp_order_server.py`（SQLite `get_order` / `list_orders`）、`src/mcp_knowledge_server.py`（资源 + 提示模板）、`src/mcp_client.py`、`src/mcp_db_tool.py`（自测输出「SO-20261101 是张伟的机械键盘 K87，¥329.00，状态已完成。」） | ✅（stdio 本地；未做远程传输、权限分级、超时预算） |
| R5 | RAG 链路：文档切块、向量化、召回、rerank、阈值 | A / B / E | `src/rag_retriever.py` 1045 行：`CHUNKER_VERSION='section-v2'` 分节切块、`HashingEmbedder` 256 维、`DashScopeEmbedder` 1024 维 `max_batch=10`、`rerank(top_n=3, alpha=0.6)`、`build_context` 字符预算、增量入库（sha256）、`RetryPolicy` 重试退避；14 组离线自测 | ✅（自研 JSON 向量索引 + 余弦，不是向量数据库） |
| R6 | RAG 评估意识：faithfulness、answer relevance、context precision 等指标 | A | 有 GraphRAG vs 纯向量 `--compare` 对照与阈值口径（`RagDeps.min_score=0.15`、GraphRAG `MIN_SCORE=0.30`）；**没有** RAGAS 类指标与评测集 | 🟡 只有对照实验，未做指标化评测 |
| R7 | 多轮对话 / 记忆管理 / 上下文管理 | B / E / F | `src/memory.py`（`ShortTermMemory` 窗口 + 长期事实召回，7 例单测）；`MemorySaver` 按 `thread_id` 多轮持久化；`chat_with_llm.py` 的 `Conversation` | ✅（自研轻量实现） |
| R8 | 工程意识：日志、trace、超时、重试、降级 | A / D / F | `src/observability.py` 568 行（Trace/Span、结构化 JSON 日志、metrics、token 粗估，8 组自测）；`src/agent_api.py` 请求级 Trace 中间件（响应头 `x-trace-id`）、日志脱敏；`RetryPolicy`；`_safe_invoke`、空召回不调 LLM、`llm_error` 降级；`tests/test_observability.py` 10 例 | ✅（进程内自研，非 OpenTelemetry） |
| R9 | 后端：FastAPI / REST / 鉴权 / 统一异常处理 | A / C / D | `src/agent_api.py` 512 行：`/health` `/chat` `/traces` `/metrics`、`X-API-Key`、400/401/422/500 统一 JSON、11 组离线断言；uvicorn 实跑 `/health` 200 + `--healthcheck` 退出码 0；`tests/test_agent_api.py` 13 例 | 🟡 带真实密钥的 `POST /chat` 未端到端验证（12/22 云主机 60s 未返回，原因未排查） |
| R10 | 测试与验证闭环：用测试 / 命令机器验证，而非只看「AI 说完成」 | A / D | pytest 72 例（7 个测试文件）；18 个离线自测脚本 + `graphrag_min_demo.py --compare` 均 exit 0（2026-12-25 复跑）；`requirements.txt` 9 项在全新 venv 复验 72 passed | ✅（验证闭环）；AI 编程工具那半条见 R12 |
| R11 | 多智能体协作（CrewAI / LangChain / QwenAgent 等框架实战优先） | B / E | `src/crew_min_crew.py` 275 行（Agent/Task/Crew，仅 sequential）、`src/crew_review_rework.py` 418 行（APPROVED/REWORK，`max_reworks=1`）、`src/crew_agent_tooluse.py` 420 行；**自研骨架，未安装官方 `crewai`**；无 hierarchical | 🟡 可讲协作原理与自研实现，不写「熟悉 CrewAI」 |
| R12 | AI 辅助编程重度用户（Cursor / Claude Code，会裁剪上下文、让 AI 自证完成） | A / C | 只有 Cursor 三模式分工与提示词模板的笔记（`notes/2026-11-09`、`blog/2026-12-24_cursor-multi-agent-sales-system.md`）；**本机未装 Cursor，无实操记录** | ❌ 不写 |
| R13 | 大模型认知：Token、Context Window、Temperature、幻觉与缓解 | A / B | `src/token_cost.py` 本地 token 粗估与费用折算（6 例单测）；`chat_with_llm.py` 的 `retry`/`timed` 装饰器、`chat_json` `DEFAULT_JSON_RETRIES=3` 修复；`build_context` 字符预算控上下文 | 🟡 有实现与笔记，无系统调参对比实验 |
| R14 | Docker / 容器部署 / 一键 compose | C / F | `docker/Dockerfile`、`docker/docker-compose.yml`、`.dockerignore`；只过 YAML 与结构静态检查，**两环境均无 Docker 引擎，未构建未运行** | ❌ 不写「会用 Docker」，最多写「了解」 |
| R15 | 向量数据库（Milvus / FAISS / pgvector） | B / C | 无；用 JSON 文件存向量 + 暴力余弦 | ❌ 不写 |
| R16 | 前端页面（Vue / React / JS） | C / F | 无前端（W7 欠账） | ❌ 不写 |
| R17 | 前沿：A2A 多智能体协作协议 | A | 未做（W7 欠账） | ❌ 不写 |
| R18 | 学历：本科及以上在读，计算机 / 人工智能相关专业 | A / B / D / E | 非项目证据，按本人学信网信息在简历头部如实填写；是否符合「本科在读」以招聘方口径为准 | 如实填写 |
| R19 | 每周到岗 4–5 天、连续 3 个月以上 | A / B / D | 非项目证据，投递时按课表如实作答 | 如实填写 |

统计：✅ 8 条（R1–R5、R7、R8、R10），🟡 4 条（R6、R9、R11、R13），❌ 5 条（R12、R14、R15、R16、R17），如实填写 2 条（R18、R19）。R4、R5 判定为 ✅ 但各自带一条边界备注（非远程 MCP、非向量数据库）。

## 3. 简历 5 条要点 → 证据索引（面试官追问时当场打开）

| 简历要点 | 一句话说法 | 可现场展示 | 真实踩过的坑（面试可讲） |
|---|---|---|---|
| LangGraph 客服工作流 | 「下单不直接执行，`interrupt()` 挂起等人工批准，拒绝或乱答一律按下单拒绝处理」 | `src/langgraph_customer_service.py`；`python src/langgraph_customer_service.py` 末行 | 人工决策恢复要把 `Command(resume=...)` 传回去，首次调用只会拿到 `__interrupt__` |
| 自研 RAG 底座 | 「分节切块 + 离线哈希向量/ DashScope 可切 + 重排 + 阈值 + 增量入库」 | `src/rag_retriever.py`；`python src/rag_retriever.py` | 旧版线性切块会跨两节，问「售后质保」top1 挂错标题 → 改按标题硬切（`section-v2`），索引 meta 版本不同强制全量重建 |
| 检索可控与 GraphRAG | 「没命中就不调 LLM；多跳关系写进上下文；PDF 文本层康熙部首会假阴性」 | `src/langgraph_rag_service.py`、`src/graphrag_min_demo.py --compare` | PDF 里「支 / 手」被写成部首码位 U+2E80–U+2FDF → 生成侧换字体 + 载入侧定向归一化（不做整段 NFKC，避免全角标点被改） |
| MCP 与工具护栏 | 「3 个 stdio MCP Server，ReAct Agent 通过 MCP 查 SQLite 订单；越权工具直接拦」 | `src/mcp_db_tool.py`、`src/crew_agent_tooluse.py` 自测输出 | 官方 `crewai` 依赖会顶掉既有 `mcp` / `httpx` 版本 → 改自研等价骨架，没装官方包 |
| 服务化与可观测 | 「每个请求一个 Trace，响应头带 `x-trace-id`，日志脱敏有断言」 | `src/agent_api.py`、`src/observability.py` | token / 费用是本地粗估（Span 标 `estimated=True`），不是官方 usage 账单；`/chat` 真实密钥路径未跑通 |

## 4. 不能写进简历的说法（红线）

| 别写 | 原因 |
|---|---|
| 「精通 / 熟练使用 Docker，有一键部署经验」 | 只写了 Dockerfile 与 compose，未实际构建运行 |
| 「熟悉 CrewAI / LangChain 框架」 | 官方 `crewai`、`langchain` 均未安装未使用；多智能体是自研骨架 |
| 「熟悉 Milvus / FAISS / pgvector」 | 没用过，向量检索是自研 JSON 索引 |
| 「有 RAG 评估 / RAGAS 经验」 | 只有对照实验，没有指标化评测 |
| 「实现过 A2A 多智能体协作」 | 未做 |
| 「熟练使用 Cursor / Claude Code 开发」 | 本机未装 Cursor，无实操记录；验证闭环那半条可以讲 |
| 「项目已上线 / 生产可用 / 高并发」 | 没有部署上线、没有压测；`/chat` 真实密钥路径都未验证 |
| 「独立开发了多智能体销售系统」 | 仓库没有 CRM 成品，销售场景是已有组件的映射设计（12/24 博客已如实说明） |

## 5. 差距清单（投递前可补，也可如实说「没做」）

- 真实目标 JD（如旺小宝同类岗位）尚未拿到 → 拿到后按它的原句重排第 2 节。
- 简历其余栏目（教育经历、自我评价、证书）需本人补真实信息；本文件不代填。
- 可补的硬证据（按性价比排序）：Docker 实跑 compose（需装 Docker）；`/chat` 真实密钥端到端排查（12/22 起挂起未定位）；RAGAS 或自写评测集 10–20 题；A2A 最小委派 demo；前端页面。
- 不可补也不应写的：官方 CrewAI 实战、Cursor 实操 —— 除非真的用起来。
