# MA-ai-agent-learning

中文 | [English](README_EN.md)

## 项目简介

八周 AI Agent 自学项目的练习与产物仓库：从 LLM 调用、ReAct 骨架、工具与记忆，到 MCP 自定义服务、LangGraph 工作流编排，再到多智能体协作与 RAG 知识库检索，按周推进并以离线自测验证。

- 26 个 Python 模块（`src/`）+ 72 个 pytest 单元测试（`tests/`），另有可观测、FastAPI 最小接口与 Docker 部署骨架。
- 所有自测都能离线运行：不配密钥也能断言意图路由、工具调用、检索、兜底与异常分支（真实 LLM 路径通过 `.env` 的 `DASHSCOPE_API_KEY` 开启）。
- 按 `notes/` 每日笔记与 `blog/` 阶段复盘逐周沉淀，过程与取舍都留在仓库里。

> 密钥只从本地 `.env` 读取，不写入代码、笔记或提交记录；`.env` 已被 `.gitignore` 排除，不入库。

## 阶段进度

| 周次 | 主题 | 主要产物 |
|---|---|---|
| W1–W2 | LLM 调用、JSON / SSE、Token 成本、对话历史 | `chat_with_llm.py`、`stream_chat.py`、`token_cost.py`、`memory.py` |
| W3 | ReAct 骨架、Function Calling、工具路由 | `min_agent.py`、`tools.py` |
| W4 | MCP Server / Client、订单数据库桥接、知识库资源 | `mcp_hello_server.py`、`mcp_order_server.py`、`mcp_knowledge_server.py`、`mcp_db_tool.py`、`mcp_client.py` |
| W5 | LangGraph 状态机工作流编排 | `langgraph_min_graph.py`、`langgraph_intent_routing.py`、`langgraph_customer_service.py` |
| W6 | CrewAI 多智能体骨架、RAG 知识库检索、GraphRAG 对照、PDF 语料接入 | `crew_min_crew.py`、`crew_review_rework.py`、`crew_agent_tooluse.py`、`rag_retriever.py`、`langgraph_rag_service.py`、`graphrag_min_demo.py`、`scripts/make_pdf_corpus.py` |
| W7（顺延） | 原文主题：A2A 协议 + 全栈工程化部署；实际只做了周日可观测 + 最小部署骨架 | `observability.py`、`agent_api.py`、`Dockerfile`、`docker-compose.yml`、`.dockerignore` |
| W8（2026-12-21–12-27） | 项目收尾：目录整理 `src/` `tests/` `docs/` `docker/`、单元测试、发布准备 | `tests/`（pytest 72 例）、`src/`、`docker/`、`README.md`、`README_EN.md`、`LICENSE`、`blog/`（第 4 篇草稿）、`resume/`（简历底稿 + JD 逐条映射 + 投递包）、`interview/`（面试话术三题） |

注：2026-12-21 起除 `scripts/` 外，全部 `.py` 已迁入 `src/`，表中文件名均位于 `src/`。

## 目录结构

```
.
├── src/                            # 全部业务代码（扁平模块，顶层绝对导入；2026-12-21 从根目录迁入）
│   ├── rag_retriever.py            # W6 切块 / 向量化 / 向量库 / 召回 / 重排 / 上下文拼接
│   ├── langgraph_rag_service.py    # W6 检索作为独立节点的客服工作流（意图路由 + 未命中不调 LLM）
│   ├── observability.py            # W7 可观测：结构化 JSON 日志 / 调用链 Trace·Span / token 成本计量
│   ├── agent_api.py                # W7 FastAPI 最小 REST（/health /chat /traces /metrics）+ 鉴权 + 异常兜底
│   ├── graphrag_min_demo.py        # W6 规则建图 + 实体链接 + 2 跳扩展（传统 RAG 对照 demo）
│   ├── crew_min_crew.py            # W6 Agent/Task/Crew 最小骨架
│   ├── crew_review_rework.py       # W6 评审 + 返工回路
│   ├── crew_agent_tooluse.py       # W6 多智能体混编工具与记忆
│   ├── langgraph_customer_service.py   # W5 客服工作流主脚本（意图路由 + 工具 + HITL + 兜底）
│   ├── langgraph_intent_routing.py # W5 意图识别 → 条件路由骨架
│   ├── langgraph_min_graph.py      # W5 官方最小图跑通
│   ├── min_agent.py / tools.py / memory.py   # W3 ReAct 骨架、工具注册表、记忆
│   ├── mcp_*_server.py / mcp_db_tool.py / mcp_client.py  # W4 MCP 服务与桥接
│   └── chat_with_llm.py            # LLM 调用层（chat_completion / chat_json，含重试与兜底）
├── tests/                          # W8 pytest 单元测试（conftest 把 src/ 加进 sys.path；72 例）
│   ├── conftest.py                 # 路径注入 + 共享夹具 core_docs / core_index
│   ├── test_tools.py               # 计算器求值 / 非法表达式拦截 / 注册表 schema
│   ├── test_token_cost.py          # token 粗估与费用折算
│   ├── test_memory.py              # 短期窗口 / 长期事实召回与落盘
│   ├── test_min_agent.py           # ReAct 输出解析
│   ├── test_rag_retriever.py       # 分节切块 / 建库 / 问答兜底 / 重试退避 / 增量入库
│   ├── test_observability.py       # Span·Trace / 成本计量 / 指标 / JSON 日志 / 环形缓冲
│   └── test_agent_api.py           # REST 接口 / 鉴权 / 校验 / 500 兜底 / 日志脱敏
├── docker/
│   ├── Dockerfile                  # W7 部署镜像（构建上下文是仓库根目录）
│   └── docker-compose.yml          # W7 一键启动骨架（相对路径相对 docker/ 解析）
├── .dockerignore                   # 留在仓库根目录：构建上下文根的忽略清单
├── .gitignore                      # 不入库清单：.env / 缓存 / 虚拟环境 / 本地生成物
├── scripts/
│   └── make_pdf_corpus.py          # Markdown 语料 → 真实中文 PDF（chromium 无头打印）
├── notes/                          # 每日学习笔记
├── blog/                           # 阶段复盘博客草稿
├── resume/                         # 简历底稿：项目经历投递版 + JD 逐条映射 + 投递包（公开仓库，不含个人联系方式）
├── interview/                      # 面试话术三题：为何选 LangGraph / MCP vs 传统 function call / RAG 如何优化召回
├── docs/                           # MCP 调用链路存档、RAG 模块地图、PDF 语料源（corpus/*.md）
├── data/                           # 知识库语料（knowledge/*.md、生成物 *.pdf 不入库）与本地 SQLite 示例库（不入库）
├── LICENSE                         # MIT License
└── requirements.txt / README.md / README_EN.md
```

## 系统架构图

仓库按「接入层 → 编排层 → 能力层 → 基础设施层」四层组织；各层都是可独立运行、离线可测的模块，`agent_api.py` 是目前唯一面向外部的入口。

```mermaid
flowchart TB
    subgraph ACCESS[接入层]
        API[agent_api.py · FastAPI REST /health /chat /traces /metrics · X-API-Key 鉴权 · 统一异常兜底]
        CLI[命令行入口 · python src/xxx.py 逐个脚本离线自测]
    end
    subgraph ORCH[编排层 · LangGraph StateGraph]
        WF1[langgraph_customer_service.py · 意图路由 · 工具调用 · interrupt 人工确认]
        WF2[langgraph_rag_service.py · 检索独立节点 · 阈值过滤 · 未命中不调 LLM]
        WF3[langgraph_intent_routing.py · 条件路由骨架 · MemorySaver 多轮持久化]
    end
    subgraph CAP[能力层]
        RAG[rag_retriever.py · 分节切块 · 向量化 · 召回 · 重排 · 增量入库]
        GR[graphrag_min_demo.py · 规则建图 · 实体链接 · 2 跳扩展]
        TOOLS[tools.py · min_agent.py · ReAct 骨架 · 工具注册表]
        MEM[memory.py · 短期窗口 · 长期事实]
        MCP[mcp_*_server.py · mcp_db_tool.py · mcp_client.py · 自定义 MCP 服务与客户端]
        CREW[crew_* · 多智能体协作骨架]
    end
    subgraph INFRA[基础设施层]
        LLM[chat_with_llm.py · chat_completion / chat_json · 重试与 JSON 兜底]
        OBS[observability.py · Trace / Span · 结构化 JSON 日志 · 指标]
        TC[token_cost.py · token 粗估与费用折算]
        STORE[(JSON 向量索引 · SQLite 订单库 · data/knowledge 语料)]
    end
    API --> WF1
    API --> WF2
    CLI --> WF1
    CLI --> WF2
    CLI --> CREW
    WF1 --> TOOLS
    WF2 --> RAG
    WF3 --> WF1
    RAG --> GR
    RAG --> STORE
    RAG --> LLM
    WF1 --> LLM
    WF2 --> LLM
    TOOLS --> LLM
    TOOLS --> MEM
    TOOLS --> MCP
    MCP --> STORE
    API -. span 与结构化日志 .-> OBS
    OBS --> TC
    tests[tests/ · pytest 72 例] -. 离线断言 .-> CAP
```

- 接入层：`agent_api.py` 把编排层暴露为 REST，每个请求生成独立 Trace 并写结构化 JSON 日志；测试与学习阶段直接跑 `src/` 下各脚本的离线自测。
- 编排层：LangGraph `StateGraph` 负责状态、条件边与多轮持久化；W5 客服流含人工确认中断，W6 RAG 流把检索做成独立节点并带三层兜底。
- 能力层：RAG 底座、GraphRAG 对照、工具与 ReAct 骨架、记忆、MCP 服务与多智能体骨架互不依赖，可单独替换。
- 基础设施层：LLM 调用统一走 `chat_with_llm.py`（重试 + JSON 兜底）；可观测与 token 成本为进程内轻量自研实现。

## 技术栈

| 类别 | 选型（括号内为本机实测版本） | 用途 |
|---|---|---|
| 语言与运行时 | Python 3.12（3.12.11） | 标准库 `dataclasses` / `pathlib` / `sqlite3` / `asyncio` / `unicodedata` |
| LLM 接入 | 阿里云百炼 DashScope（`qwen-plus`），`requests` + `httpx` | `chat_with_llm.py` 封装 `chat_completion` / `chat_json`，含重试与兜底；密钥只读 `.env` |
| 工作流编排 | LangGraph 1.2（1.2.24）+ `MemorySaver` checkpointer | W5 客服工作流、W6 RAG 工作流、意图路由 |
| MCP | 官方 Python SDK `mcp` 2.3.0 | stdio 自定义 Server / Client、资源与提示模板、SQLite 订单库桥接 |
| Web 服务 | FastAPI 0.168.3 + uvicorn 0.55.0 + pydantic 2.14.4 | `agent_api.py` REST 接口、`X-API-Key` 鉴权、健康检查 |
| RAG 检索 | 自研 `rag_retriever`（离线哈希向量 256 维 / DashScope embedding 可切换） | 分节切块、召回、重排、上下文拼接、JSON 索引持久化与增量入库，无外部向量库依赖 |
| 文档解析 | pypdf 7.3.1 | 知识库 PDF 文本载入（PDF 为生成物，不入库） |
| 测试 | pytest 9.2.0 | `tests/` 72 个离线用例，`conftest.py` 负责 `src/` 路径注入与共享夹具 |
| 可观测 | 自研 `observability.py` | 调用链 Trace / Span、token 与费用粗估、JSON 日志、指标、环形缓冲 |
| 部署 | Dockerfile + Docker Compose + `.dockerignore` | 容器入口 `python src/agent_api.py --serve`；**尚未实跑 compose** |

依赖清单以 `requirements.txt` 为准；除 `requirements.txt` 外无额外依赖。

## W5 客服工作流状态流程图

`langgraph_customer_service.py` 基于 LangGraph `StateGraph`：规范化输入 → 空输入拦截 → 意图分类 → 四类分支；下单意图进入 `interrupt()` 人工确认，批准后占位下单，拒绝则取消；各工具调用经 `_safe_invoke` 做异常文本兜底。状态按 `thread_id` 由 `MemorySaver` 持久化。

```mermaid
flowchart TD
    START([开始]) --> normalize[normalize 规范化输入：去空白 / 小写]
    normalize --> D1{输入为空?}
    D1 -- 是 --> empty[empty_node 空输入提示，不分类不调工具]
    D1 -- 否 --> classify[classify 意图分类：LLM JSON，失败降级关键词]
    classify --> D2{意图路由}
    D2 -- order_query 查单 --> order[order_node get_order / list_orders]
    D2 -- product_recommend 推荐 --> product[product_node recommend_products]
    D2 -- chitchat 闲聊 --> chat[chat_node LLM 应答，异常固定话术]
    D2 -- order_create 下单 --> confirm[confirm_node interrupt 人工确认]
    order --> finalize[finalize 收尾：累积历史 / 轮次 / 链路]
    product --> finalize
    chat --> finalize
    empty --> finalize
    confirm --> D3{人工决策}
    D3 -- approve 批准 --> approved[approved_node create_order 占位下单]
    D3 -- reject 拒绝 --> rejected[rejected_node 取消，不调下单工具]
    approved --> finalize
    rejected --> finalize
    finalize --> END([结束])
```

**关键节点与兜底**

- `route_empty`：规范化后判空，空输入直连 `empty_node`，不消耗分类 / 闲聊调用。
- `route_by_intent`：四类意图映射到处理节点；未知意图兜底闲聊节点。
- `route_confirm`：人工决策为批准才走 `approved_node`，其余一律按拒绝处理。
- `_safe_invoke`：查单 / 推荐 / 下单工具统一兜底，执行器抛异常转可读错误话术；下单失败回「下单未成功」，不误报已登记。
- `CustomerState`：`user_input / normalized / intent / classify_source / reply / last_node / tool_observation / tool_calls / decision / order_summary / history / turns / steps / route_note`。

## W6 RAG 知识库链路

`rag_retriever.py` 负责底座（切块 → 向量化 → 召回 → 重排 → 拼接），`langgraph_rag_service.py` 把检索做成图里的一个独立节点，`graphrag_min_demo.py` 是绕开底座排序的对照实验。模块地图与调参口径见 `docs/rag-module.md`。

```mermaid
flowchart TD
    START([用户提问]) --> normalize[normalize 规范化 + steps/llm_calls 清零]
    normalize --> classify[classify 意图分类]
    classify --> D1{意图}
    D1 -- kb_query --> retrieve[retrieve_node 召回 top_k=6 → 重排 top_n=3 → 阈值 min_score=0.15]
    D1 -- order_query --> order[order_node MCP 查单]
    D1 -- chitchat --> chat[chat_node 闲聊]
    retrieve --> D2{retrieved 为空?}
    D2 -- 是 --> nohit[no_hit_node 固定话术，LLM 调用 0 次]
    D2 -- 否 --> answer[answer_node 拼 context 调 LLM]
    answer --> finalize[finalize]
    order --> finalize
    chat --> finalize
    nohit --> finalize
    finalize --> END([结束])
```

**关键点与兜底**

- `retrieve_node` 先把 `retrieved / context / citations / candidate_count` 写进 state，`answer_node` 才调模型，不花调用就能看召回结果。
- `route_retrieve`：空召回走 `no_hit_node`，**不调 LLM**；检索抛异常记 `retrieve_error` 转可读话术，不让整轮崩。
- `answer_node`：模型抛错退回原始资料并标 `llm_error`，返回空串标 `empty_answer`。
- `RagDeps.retriever` 可注入，换向量库只改这一处绑定。

### PDF 语料怎么进知识库

`data/knowledge/` 支持 `.md` / `.txt` / `.pdf`。PDF 不让它手工入库，而是由脚本从 Markdown 源重建：

```text
docs/corpus/after-sales-handbook.md   （源，入库，可读可 diff）
        │  scripts/make_pdf_corpus.py  （chromium 无头打印）
        ▼
data/knowledge/after-sales-handbook.pdf  （生成物，.gitignore 排除）
```

- 选 chromium 打印而不是手写 PDF 对象：手写 Type0 字体要自造 ToUnicode CMap，中文文本层极易变成不可提取的乱码。
- **踩到的坑**：Noto CJK 系列渲染中文时，文本层会把部分汉字写成「康熙部首」码位（支→`⽀`、手→`⼿`），关键词检索直接假阴性。两处修：生成侧字体优先 `AR PL UMing CN`（实测 1238 字符零部首残留），载入侧 `load_document` 的 PDF 分支再对 U+2E80–U+2FDF 做定向归一化兜底（外部 PDF 仍可能带部首）。不做整段 NFKC——那会顺带把全角标点改半角，切块断句规则跟着漂。
- PDF 的文本层保留视觉换行，句子可能被行尾切断，属真实 PDF 共性，未做合并。

## 快速开始

准备：Python 3.11+（实测 3.12.11）；想跑真实 DashScope 路径时，在仓库根目录放 `.env` 写入 `DASHSCOPE_API_KEY=...`（不配也能跑全部离线自测）。

```bash
# 安装依赖（pytest 也在此清单里）
python -m pip install -r requirements.txt

# 单元测试（离线，72 例；conftest 自动把 src/ 加进 sys.path）
python -m pytest tests -q

# W5 客服工作流离线自测（分类 / 闲聊 LLM 注入假实现，不发起真实 HTTP）
python src/langgraph_customer_service.py

# W6 三条 RAG 入口（均为离线自测，最后一条另起对照打印）
python src/rag_retriever.py
python src/langgraph_rag_service.py
python src/graphrag_min_demo.py --compare

# W7 可观测 + FastAPI 最小接口（均为离线自测：假 LLM / 假工具 / 离线哈希向量，不读密钥、不发真实 HTTP）
python src/observability.py
python src/agent_api.py

# 起真实服务（需仓库根目录 .env 的 DASHSCOPE_API_KEY；默认只监听 127.0.0.1:8000，API_ACCESS_KEY 非空才开鉴权）
python src/agent_api.py --serve

# 重建 PDF 语料（需要 chromium；产物被 .gitignore 排除）
python scripts/make_pdf_corpus.py

# 容器（本机需先装 Docker；在仓库根目录执行；截至 2026-12-21 尚未实际构建运行）
docker compose -f docker/docker-compose.yml up --build
```

- 入口都在 `src/`：直接 `python src/xxx.py` 即可（脚本目录 `src/` 自动进 `sys.path`，兄弟模块顶层导入生效）；换别的方式启动（如 `uvicorn agent_api:app`）需自行把 `src/` 加进 `PYTHONPATH` 或 `--app-dir src`。
- 路径锚点：`.env`、`data/` 都在仓库根目录；`src/` 里的模块用 `Path(__file__).resolve().parent.parent` 定位根目录。
- 默认真实路径：分类 / 闲聊走 `chat_with_llm`，工具分派走 `tools.execute_tool`；需在 `.env` 配置 `DASHSCOPE_API_KEY`。
- 自测时通过 `ServiceDeps` 注入假分类器 / 假闲聊 / 假执行器，便于离线断言各分支与兜底。
- RAG 侧 `resolve_embedder('auto')` 有密钥走 DashScope，无密钥降级离线哈希向量（256 维）；`import` 阶段不读 `.env`。
- 自测固定用 `CORE_DOCS` 两份 md（16 块，2026-12-19 分节切块后）做基线，**不做目录扫描**：`data/knowledge/` 追加语料不应把已量化的断言掀翻。

## Demo

以下均为 2026-12-22 在仓库最终树上的真实输出摘录（离线路径，不依赖密钥）。

> 注：耗时、trace_id 等随每次运行变化，以下为某次运行的原样摘录。

**1. 单元测试**

```text
$ python -m pytest tests -q
........................................................................ [100%]
72 passed in 6.74s
```

**2. GraphRAG 与传统 RAG 对照（`--compare`）**

```text
$ python src/graphrag_min_demo.py --compare

问题：无线鼠标 M2 的质保是多久
  命中实体：无线鼠标 M2、鼠标类  候选 22
  传统 RAG：0.360 after-sales-handbook.pdf#11 | 0.349 product-catalog.md#2 | 0.331 after-sales-handbook.pdf#8
  图增强  ：0.545 product-catalog.md#2 | 0.359 product-catalog.md#7 | 0.259 after-sales-handbook.pdf#5
     2 跳：全品类 -has_policy-> 7天质量问题换新
     2 跳：全品类 -has_policy-> 15天质量问题换新
```

**3. RAG 底座自测（`rag_retriever.py` 节选）**

```text
[7] 空召回兜底：LLM 调用 0 次，回答「未检索到相关资料」
[12] 增量入库：零变更 embed 0 次；改 1 篇只 embed 9 块；删 1 篇移除生效，均与全量重建一致
[14] 重试退避：429/503 后第三次成功（等 0.5s、1.0s）；400 重试 0 次；429 连败 3 次用尽即抛；超时重试 1 次成功；检索失败降级不调 LLM

=== RAG 自测通过：切分 + 建库 + 召回 + 重排 + 拼接 + 端到端问答 + 空召回兜底 + 增量入库 + 失败重试退避 ===
```

**4. RAG + LangGraph 融合服务自测（`langgraph_rag_service.py` 节选）**

```text
[7] 未命中兜底（LLM 调用 0 次）：知识库里没有检索到与这个问题相关的资料（候选 0 条，均低于相关度阈值）；可以说得具体些（比如型号），或转人工客服。
[8] 检索异常兜底：知识库检索暂时不可用：RuntimeError: 向量库连接断开；请稍后重试，或转人工客服。

=== RAG+LangGraph 融合自测通过：检索作为独立节点 + 阈值过滤 + 未命中/检索异常/生成异常兜底 + 订单分流 + 多轮持久化 ===
```

**5. FastAPI 接口：离线自测与真实起服务**

```text
$ python src/agent_api.py
[7] GET /metrics：requests=7 errors=0 avg=10.11ms total=¥0.001864 qwen-plus 调用 7 次
[10] 未捕获异常：500 internal_error + trace_id=tr_be73ffef6765；request.error 已写日志；errors→1
[11] 日志脱敏：23 行 JSON 日志中不含用户原文、API Key、DASHSCOPE 字样
```

```text
$ python src/agent_api.py --serve
$ curl -s http://127.0.0.1:8000/health
{"status":"ok","service":"rag-customer-service","traces_buffered":0}
# 响应头带 x-trace-id，例如 tr_11993ca2cd8a
```

- 以上 `python src/agent_api.py` 的 11 组离线断言全部注入假 LLM / 假工具，不读密钥、不发真实 HTTP；`--serve` + `/health` 为 2026-12-22 云主机实测（HTTP 200，`--healthcheck` 退出码 0）。
- **未包含**：Demo 录屏 / GIF（未录）、前端页面（未做）、`POST /chat` 的真实密钥端到端返回（2026-12-22 云主机实测 60 秒内未返回，原因未排查，见「已知边界与遗留」）。

## 技术博客（草稿，尚未发布到平台）

| # | 草稿 | 主题 | 对应周 |
|---|---|---|---|
| 1 | [我用 Cursor 搭第一个调大模型的脚本](blog/2026-11-15_first-llm-script.md) | LLM 最小调用、重试 / 超时 / JSON 降级 | 第 2 周 |
| 2 | [给 Agent 接上数据库：MCP 实战](blog/2026-11-29_mcp-agent-database.md) | SQLite 订单库包成 MCP Server 并接进 ReAct Agent | 第 4 周 |
| 3 | [从 0 搭一个带知识库的客服 Agent](blog/2026-12-13_rag-customer-service-agent.md) | RAG 切块 / 召回 / 重排、LangGraph 检索节点、GraphRAG 对照 | 第 6 周（计划口径第 2 篇发布稿） |
| 4 | [用 Cursor 从零开发多智能体销售系统](blog/2026-12-24_cursor-multi-agent-sales-system.md) | 多智能体销售场景映射：LangGraph 客服 + CrewAI 风格三件套 + RAG + Cursor 三模式提示词 | 第 8 周（计划口径第 3 篇发布稿） |

- 4 篇都是仓库内的草稿，**均未发布到掘金 / 知乎等平台**（发布需本人账号操作）。
- 第 4 篇标题沿用计划原文；文中开头与第十节如实交代：本机未安装 Cursor（Cursor 部分是操作路线与提示词，不是实操录屏 / 截图），仓库里没有 CRM 式销售系统成品，销售场景是已有通用组件的映射设计。

## W5 检查点对照

- [x] `langgraph_customer_service.py`：含意图路由 + 工具调用 + 人工确认的客服工作流跑通（离线 13 例断言通过）。
- [x] 画出一张 LangGraph 状态流程图（见上方 Mermaid 图，随本 README 入库）。

## W6 检查点对照

- [x] 多角色协作可运行：`crew_min_crew.py` / `crew_review_rework.py` / `crew_agent_tooluse.py` 均离线自测通过。**注**：用自研骨架实现，未安装官方 `crewai`（依赖过重、会升级既有 `mcp`/`httpx`），属等价达成而非原文形态。
- [x] RAG 对知识库 **PDF** 检索增强问答：2026-12-14 补齐。装 `pypdf 7.3.1`，`docs/corpus/after-sales-handbook.md` 经 `scripts/make_pdf_corpus.py` 生成 2 页中文 PDF（1238 字符，2 页），`load_document` 解析后进索引 → 全库 3 篇 / 39 块（md 22 + PDF 17；2026-12-19 分节切块后为 md 16 + PDF 17 = 33 块）；问「USB 扩展坞掉盘怎么办」top1 = `after-sales-handbook.pdf#13`（0.348），问「电子专票什么时候能申请」top1 = `#16`（0.346），均被引用进上下文。**注**：PDF 是生成物、不入库，clone 后需先跑脚本；无 `pypdf` 或 PDF 缺失时自测会打印提示而不是判过。
- [~] 技术博客：`blog/2026-12-13_rag-customer-service-agent.md` 草稿完成并入库，**尚未发布到平台**（需本人账号操作）。

## W7 进度

计划原文（W7 段）所在桌面自 12/11 起离线，直到 **12/20 桌面恢复在线才第一次读到原文**：W7（12/14–12/20）主题是「A2A 协议 + 全栈工程化部署」（周一双 Agent A2A、周三 FastAPI 封装、周四鉴权·流式·异常、周五 Docker、周六前端、周日可观测 + 一键 compose）。因此 12/14–12/19 实际做的是逐日关闭已量化的 RAG 遗留缺口，**不属于 W7 原文待办**；周一至周六原文待办全部欠账，W7 按计划「检查点不过就顺延」整体顺延。

- 12/14：W6 检查点②（PDF 检索增强）补齐 —— 装 `pypdf`、加 PDF 语料生成脚本、修康熙部首归一化。
- 12/15：`graphrag_min_demo` 规则抽取三处真实缺陷 —— 政策行数字串号（抽出过「8715天」）、PDF 品类质保表整句丢弃（扩展坞类 / 包类无政策）、故障实体完全缺失。
- 12/16：`graphrag_min_demo` 补「图路径事实」——复合问题（故障 + 质保 / 换新意图）在上下文开头附 `【图关系事实】`（`policy_intents` + `policy_facts`）；补「各类别 belongs_to 全品类」覆盖面边，让换新政策可达；修 `rag_retriever.build_context` 截断时多出 3 字符的预算偏差（预算 120 实测 123 → 严格 ≤ 120）。图规模 26 关系（原 21，+5 条类别→全品类），自测 19 → 23 组。详见 `notes/2026-12-16_graph-path-facts.md`。
- 12/17：`rag_retriever` 补**增量入库** —— `build_index(..., index_path=..., incremental=True)` 按文档 sha256 指纹比对，未变文档复用旧块与旧向量（embedding 0 次调用），改动文档只重embed该篇，删除文档即移除；`VectorStore.save/load_with_meta` 落盘 meta（向量化器签名 / 切块参数 / 文档指纹），旧索引缺 meta、损坏、切块参数或向量化器不一致时退回全量重建并写 `notes`。默认 `incremental=False`，旧调用行为不变。自测 10 → 13 组。详见 `notes/2026-12-17_incremental-index.md`。
- 12/18：`rag_retriever` 补**失败重试退避** —— `DashScopeEmbedder.embed` 每批请求遇 429 / 5xx 或 httpx 超时、网络错误时归为 `TransientError`，按 `RetryPolicy`（默认 3 次，0.5s → 1.0s 指数退避，封顶 4s）重试，400/401 等永久错误当场抛不重试；`answer_with_rag` 检索阶段抛错降级为「【检索暂时不可用】…」且不调 LLM，不再整轮抛错。`transport` / `sleep` 可注入，自测 13 → 14 组。详见 `notes/2026-12-18_retry-backoff.md`。
- 12/19（周六）：`rag_retriever.chunk_text` 改为**按 Markdown 标题硬切小节**（技术债 #2）并做周末检查点核对。旧实现整篇线性切块，块会跨两节：`product-catalog.md#9` 块首挂「耳机支架」标题、正文却是内胆包选购；问「售后质保」top1 是挂「笔记本内胆包」标题的 `#10` 0.512。现在小节内再按 180 字符断句、续块补小节标题，块不跨节；core 22 → 16 块，全库 39 → 33 块。自测 [1] 加断言「每块至多一个标题行、以所属标题开头」；索引 meta 加 `chunker: section-v2`，旧切块规则的索引开增量退回全量（[13] 加第 4 种退回）；`graphrag_min_demo` 同步重算块 id 与阈值口径（core 16 块），并补「类别种子 → 成员产品」逆向 1 跳展开（修「内胆包怎么选尺寸」产品块拿不到邻近度加分）。自测仍 14 / 14 / 23 组，全部通过。详见 `notes/2026-12-19_section-aware-chunking.md`。
- 12/20（周日）：新增 `observability.py`（结构化 JSON 日志 / 调用链 Trace·Span / token 成本计量，8 组离线自测）与 `agent_api.py`（FastAPI 最小 REST：`/health` `/chat` `/traces` `/metrics` + `X-API-Key` 鉴权 + 400/401/422/500 统一 JSON 兜底 + 请求级 Trace 中间件，11 组离线自测）；补 `Dockerfile`、`docker-compose.yml`、`.dockerignore`，`requirements.txt` 登记 `fastapi` / `uvicorn` / `pypdf`。真起 uvicorn 验证 `/health` 200 + `--healthcheck` 退出码 0。**未执行 `docker compose up`**（Windows 与云主机均无 Docker 引擎），容器文件只过 YAML / 结构静态自检。详见 `notes/2026-12-20_observability-and-deploy.md`。

## W7 检查点核对（2026-12-19 周六）

- 计划原文（W7 段）仍未读到（Windows 桌面自 12/11 起离线，云主机无副本）→ 本周主题、逐日待办、检查点都无法对照原文，**不判定 W7 为「达成」**。
- 能对照的只有仓库里已量化的缺口（`docs/rag-module.md` 第八节）与 W6 遗留：
  - [x] 技术债 #2 块内跨小节混杂：12/19 分节硬切修复。
  - [x] 技术债 #3 `build_context` ±3 字符预算偏差：12/16 修。
  - [x] 技术债 #5 无增量入库：12/17 修（需显式 `incremental=True`）。
  - [x] 技术债 #7 失败即整轮抛错、无重试退避：12/18 修。
  - [x] 技术债 #1 短块抢占 top1：原证据 12/19 复测不复现（「售后质保」top1 已是售后块 `product-catalog.md#7` 0.527；CORE_DOCS 16 块下导语块 0.180 排第 3，全量 33 块下不在 top3）。
  - [x] W6 检查点② PDF 检索增强：12/14 补齐。
  - [ ] 技术债 #4 无 MMR：未修（12/17 探针 lam=0.7 会误伤选购问题）。
  - [ ] 技术债 #6 实体消歧弱：12/19 只修了「类别种子到不了成员产品」，型号类误链仍在。
  - [ ] 技术债 #8 阈值缝隙窄 + GraphRAG 权重未按新块重调：12/19 新记，未修。
  - [~] W6 检查点③ 博客发布：`blog/2026-12-13_rag-customer-service-agent.md` 草稿入库，未发平台。
- 周末回归：`rag_retriever.py` 14 组、`langgraph_rag_service.py` 14 组、`graphrag_min_demo.py` 23 组、W5 客服 13 例、crew 三件套均 exit 0。

## W7 计划原文与最终核对（2026-12-20 周日）

12/20 读到计划原文后补记：上节（12/19）是当时读不到原文、只能对照仓库缺口做的中途核对，**不等于 W7 原文检查点**。按原文最终核对：

- [ ] 两个 Agent 通过 A2A 完成一次任务委派 —— 未做（周一 / 周二待办欠账）。
- [ ] FastAPI 接口 + 前端页面 + docker-compose.yml 一键启动成功 —— 未达成：FastAPI 最小接口离线自测通过、compose 文件已写；但无前端页面，且 `docker compose up` 未实际运行（两环境均无 Docker 引擎）。
- [ ] 录一段 Demo 视频/GIF —— 未做。
- 结论：W7 检查点 0/3，**W7 顺延**，不判定达成；欠账清单见 `notes/2026-12-20_observability-and-deploy.md` 第 6 节。

## W8 进度（2026-12-21 起）

计划原文（12/21–01/01）主题：项目收尾 + GitHub 发布 + 简历冲刺。周一：整理目录结构 `src/` `tests/` `docs/` `docker/`；补单元测试。

- 12/21（周一）：
  - **目录迁移**：根目录 26 个 `.py` 用 `git mv` 迁入 `src/`（保留文件历史）；6 处 `Path(__file__)` 路径锚点改为上一级（`.env`、`data/knowledge`、`data/orders.db` 仍在仓库根目录）。模块之间仍是扁平顶层绝对导入，未改造成包。
  - **docker/**：`Dockerfile`、`docker-compose.yml` 迁入 `docker/`；`.dockerignore` 留在仓库根目录（构建上下文是根目录）。compose 的 `build.context: ..`、`dockerfile: docker/Dockerfile`、`env_file: ../.env`、healthcheck `python src/agent_api.py --healthcheck`；去掉原来的 `API_ACCESS_KEY: ${API_ACCESS_KEY:-}` 插值——迁到 `docker/` 后 compose 插值读的是 `docker/.env`（不存在），会把 `env_file` 传进去的值覆盖成空串，现改由 `env_file` 原样传入（不设或留空即不鉴权）。
  - **docs/**：原样保留（已有 MCP 调用链存档、`rag-module.md`、PDF 语料源 `corpus/`）。
  - **单元测试**：新增 `tests/`（`conftest.py` + 7 个测试文件，72 个 pytest 用例）：tools 10、token_cost 6、memory 7、min_agent 6、rag_retriever 20、observability 10、agent_api 13。`requirements.txt` 追加 `pytest>=8`。
  - **验证**：迁移后 19 个脚本自测 + `graphrag_min_demo.py --compare` 全部 exit 0（块数基线仍为 core 16 / 全库 33 块）；`python -m pytest tests -q` → 72 passed（约 3s）；7 个测试文件单独各跑一遍也全部通过（13 / 7 / 6 / 10 / 20 / 6 / 10）。
  - **未验证**：仍无 Docker 引擎，`docker compose -f docker/docker-compose.yml up --build` 未实际执行，新路径只过 YAML / Dockerfile 关键行静态检查。
  - 写单测时发现的两处 W1 遗留口径（今日未改逻辑，只在测试与笔记里固定现状）：`token_cost.estimate_tokens` 里 `other` 用 `findall` 匹配次数扣减，英文被多算一遍（`hello world` 返回 7 而非常识的 3）；`memory.ShortTermMemory.to_messages` 截断后只丢一条开头 assistant，若窗口内连续多条 assistant 仍会以 assistant 开头（正常成对写入不会触发）。
- 12/22（周二）：计划原文「写中英文 README：项目简介、架构图、技术栈、快速开始、Demo」。
  - `README.md`（中文）补「项目简介」「系统架构图」（四层 Mermaid 架构图：接入层 → 编排层 → 能力层 → 基础设施层）、「技术栈」表、「快速开始」（原「运行方式」改名并补准备条件）、「Demo」（5 段真实输出摘录：pytest、GraphRAG 对照、RAG 底座、RAG+LangGraph、FastAPI 自测与 `/health`）；顶部加 中文 | English 切换。
  - 新增 `README_EN.md`（英文）：Introduction / Architecture / Tech Stack / Quick Start / Demo / Repository Layout / Progress / Known Limitations，与中文版同源事实。
  - 本日未改代码与测试；文档改动后复跑 `pytest tests -q` 与 19 个脚本自测确认仍全绿。详见 `notes/2026-12-22_bilingual-readme.md`。
- 12/23（周三）：计划原文「加 MIT License、.gitignore、requirements、清理 commit」。
  - **LICENSE**：新增 `LICENSE`（MIT License，`Copyright (c) 2026 DIJ726`）。署名暂用 GitHub 账号名，要改真实姓名只需改第一行。
  - **`.gitignore` 补全**：原文件只忽略 `.env`、`.env.bak*`、`__pycache__/`、`*.pyc`、`data/*.db`、`data/knowledge/*.pdf`；现按「密钥 / Python 缓存与构建 / 编辑器 / 日志 / 本地生成物」分组，新增 `.env.*`、`*.py[cod]`、`*.egg-info/`、`.pytest_cache/`、`.venv/`、`venv/`、`build/`、`dist/`、`.vscode/`、`.idea/`、`.DS_Store`、`Thumbs.db`、`*.log`、`data/rag_index.json`。已核对：没有已跟踪文件被新规则误伤。
  - **`requirements.txt` 核查**：对照 `src/` `tests/` `scripts/` 全部 import，原有 8 项已覆盖全部第三方依赖；补显式声明 `pydantic>=2`（`agent_api.py` 直接 `from pydantic import BaseModel`，此前靠 fastapi 带出），并给每行加实测版本注释。在全新 venv（只装本文件，Python 3.12.11）里验证：`pytest tests -q` → 72 passed，19 个脚本自测 + `graphrag_min_demo.py --compare` 全部 exit 0。
  - **提交历史审计（「清理 commit」）**：全历史 100 个提交扫描——无真实密钥（只出现 `DASHSCOPE_API_KEY=...`、`sk-你的key` 之类占位）、`.env` 从未被跟踪、无二进制与大文件（最大 blob 53KB 源码）。噪音类提交两处：12/12 GraphRAG 试错链（`d8651d6` → `5d58539` → `cb8a80f` → `2c7f045`，其中两条只是给自测汇总行补一个 `+` 号）与 12/21 的 Actions 探针 / 临时迁移 workflow 提交（`c3be8e7`、`a7f33ae`、`8690279`、`3160346`；`.github/` 文件已删，不在当前树中）。**未改写历史**：改写须强制推送，云主机连接器只能追加提交、不能强推，且重写历史不可逆，需本人授权后在本地执行；这些提交只影响观感，不影响代码与克隆，决定保留原样。详见 `notes/2026-12-23_license-gitignore-requirements.md`。
- 12/24（周四）：计划原文「写第三篇博客《用 Cursor 从零开发多智能体销售系统》」。
  - 新增 `blog/2026-12-24_cursor-multi-agent-sales-system.md`（第 8 周产物；计划口径第 3 篇发布稿，仓库内第 4 篇草稿）。素材全部取自本仓库第 3–6 周真实代码与离线自测输出：LLM 调用层、工具注册表 / ReAct、MCP 订单库、LangGraph 客服工作流（HITL + 兜底）、多智能体三件套（`crew_min_crew` / `crew_review_rework` / `crew_agent_tooluse`）、RAG 与 GraphRAG 对照；Cursor 部分按官方三模式（Chat / Composer / Agent）写操作路线与提示词模板。
  - **如实声明（写在文中开头与第十节）**：本机未安装 Cursor（`notes/2026-11-09` 有记录），文中没有 Cursor 实操截图 / 录屏；仓库里没有 CRM 式「销售系统」成品，销售角色是已有通用组件的映射设计，多智能体三件套的示例角色是「研究员 → 撰稿人 → 评审」；官方 `crewai` 未用、A2A 委派未做、真实 LLM 端到端未持续验证。
  - README 新增「技术博客（草稿，尚未发布到平台）」小节，4 篇草稿相对链接全部挂上；4 篇均未发布到平台。
  - 本日未改代码与测试；复跑 `pytest tests -q` → 72 passed，18 个离线自测脚本 + `graphrag_min_demo.py --compare` 全部 exit 0。详见 `notes/2026-12-24_cursor-blog.md`。
- 12/25（周五）：计划原文「简历项目栏撰写（对照 JD 逐条映射）」。
  - 新增 `resume/README.md`：简历头部占位（`〈姓名〉` / `〈手机号〉` / `〈学校〉` 等，公开仓库不写联系方式）+ 项目经历**投递版 5 条**（LangGraph 客服工作流 / 自研 RAG 检索底座 / 检索可控与 GraphRAG / MCP 与工具调用护栏 / 服务化与可观测）+ 按真实掌握程度分级的技能栏 + 投递前检查清单。
  - 新增 `resume/jd-mapping.md`：要求池来自 6 条公开招聘信息摘要（猎聘、智联、360 校招、国聘、美图、天府招聘云，2026-12-25 检索；**未拿到本人目标岗位的真实 JD 原文**）→ 归纳 19 条要求 → 逐条给出仓库可复验证明与判定：✅ 有直接证明 8 条、🟡 部分具备 4 条、❌ 无证明 5 条、如实填写 2 条；另附「5 条要点 → 证据索引」「不能写进简历的 8 种说法」「差距清单」。
  - **明确不写的**：Docker 实跑（未构建运行）、官方 CrewAI、Milvus / FAISS / pgvector、RAGAS 类评测、A2A、Cursor 实操、生产上线、多智能体销售系统成品。
  - 本日未改代码与测试；复跑 `pytest tests -q` → 72 passed，18 个离线自测脚本 + `graphrag_min_demo.py --compare` 全部 exit 0。详见 `notes/2026-12-25_resume-jd-mapping.md`。
- 12/26（周六）：计划原文「准备面试话术：为何选 LangGraph？MCP vs 传统 function call？RAG 如何优化召回？」（Windows 桌面在线，已核对原文第 129–146 行）。
  - 新增 `interview/interview-qa.md`：速答卡 + 三题正文，每题含「30 秒版 → 对比表 / 原理 → 项目证据（文件 / 常量 / 实测数字）→ 踩过的坑 → 追问与答 → 底线别这样说」；文末附通用红线、开讲前可复跑的离线命令与参考资料链接。
  - 三题主线：① 选 LangGraph 是手搓 ReAct 之后为状态持久化 / 条件路由 / 人工确认中断而选；② MCP 与 function calling 不在同一层（模型侧调用意图 vs 工具侧开放协议，项目里经 `mcp_db_tool.py` 把订单 MCP 工具桥接回注册表）；③ RAG 召回按切块 / 查询 / 召回 / 重排 / 阈值 / 评估分环节治，列出分节硬切、字面覆盖度重排、阈值过滤、增量索引、PDF 部首归一、GraphRAG 对照的实测前后数字。
  - 如实边界：仓库的 function calling 是 ReAct 文本协议、未接原生 `tools` 字段；LangGraph 生产级 checkpointer、RAG 的 query 改写 / 混合检索 / 交叉编码器 rerank / 标注集评测均未做，文档里写明「没做」。
  - 本日未改代码与测试；复跑 `pytest tests -q` → 72 passed，客服工作流 / RAG 服务 / 检索底座 / MCP 客户端与桥接 / crew 三件套共 8 个脚本 + `graphrag_min_demo.py --compare` 全部 exit 0。详见 `notes/2026-12-26_interview-talking-points.md`。
- 12/27（周日）：计划原文「正式将项目设为 Public、投出实习申请（含旺小宝同类岗位）」；总检查点「Public 发布且 README/Demo/架构图/License 齐全 / 3 篇技术博客链接挂进 README / 简历完成，每条招聘要求都有对应证明」（Windows 桌面今日不在线，原文按 12/26 直接读取的 W8 段落）。
  - **Public 核实（未改任何设置）**：GitHub 连接器返回 `private=false`、`visibility=public`、MIT License、默认分支 `main`；匿名访问 raw README HTTP 200（44928 字节）、codeload 源码包 HTTP 200（343914 字节）。
  - **实际投递未完成**：投递需本人招聘平台账号、真实姓名 / 联系方式 / 教育经历和真实目标 JD，助手不能代填代投。另当日检索到旺小宝在招的是「算法实习生」，BOSS 直聘摘要显示要求硕士、5 天/周、6 个月、职责偏训练算法，与本科在读硬门槛不符（只读搜索摘要，未打开原页）。
  - 新增 `resume/application-kit.md`：旺小宝岗位核对 + 5 个本科可投候选岗位摘要 + BOSS 打招呼 / 邮件模板 + 投递当天 10 分钟清单 + 投递记录表（全部用占位符，不写个人信息）；`resume/README.md` 目录补链接。
  - 本日未改代码与测试；最终回归：`pytest tests -q` → 72 passed，18 个离线自测脚本 + `graphrag_min_demo.py --compare` 全部 exit 0。详见 `notes/2026-12-27_w8-final-checkpoint.md`。

## W8 检查点对照（2026-12-27 最终核对）

> 12/27 周日最终核对：三项检查点 **0 项完全达成、3 项部分达成（`[~]`）**；按原文「1/1 前必须达成」口径未全部达成，不追认。

- [~] GitHub 项目 Public 发布，README/Demo/架构图/License 齐全 —— **Public 已核实**（连接器 `private=false`、`visibility=public`；匿名 HTTP 200 可读 README 与下载源码包）；中英文 README、Mermaid 架构图、MIT License（GitHub 识别为 MIT）齐全；Demo 节有 5 段真实输出摘录，**但无录屏 / GIF**；无前端页面，`docker compose up` 未实跑，`agent_api` 真实密钥 `/chat` 未端到端验证。
- [~] 3 篇技术博客链接挂进 README —— 4 篇草稿（含计划口径 3 篇发布稿）相对链接已挂进 README；**均未发布到平台**（需本人账号）。
- [~] 简历完成，每条招聘要求都有对应证明 —— `resume/README.md`（头部占位 + 项目经历投递版 5 条 + 分级技能栏）、`resume/jd-mapping.md`（19 条要求：✅ 8 / 🟡 4 / ❌ 5 / 如实填写 2）、`resume/application-kit.md`（投递包）已完成；**真实目标 JD 原文尚未拿到**，教育经历与联系方式为占位待本人补，**尚未实际投递**。

**最终结论**：W8 检查点 0/3 完全达成、3 项 `[~]`。差的三件事都需本人操作：桌面录屏 Demo 并嵌入 README、用本人账号把博客发布到平台、用真实信息与真实 JD 实投（步骤见 `resume/application-kit.md` 与 `notes/2026-12-27_w8-final-checkpoint.md`）。

## 已知边界与遗留

- **PDF 语料依赖 chromium**：PDF 是生成物、不入库，重建要本机有 `chromium` / `chrome`；换机器或字体不同，文本层可能带康熙部首（载入侧已做归一化兜底）。
- **PDF 文本层保留视觉换行**：句子会被行尾切断，未做跨行合并；对 180 字符切块影响有限，但短句场景需要留意。
- **图增强的偏向没被完全消掉**：2026-12-15 补了故障实体（`extract_faults`）、修了政策抽取串号、并让类别实体的块不参与邻近度加分，故障类与选购类问题的 top1 都回到了正确块（详见 `notes/2026-12-15_graphrag-fault-entities.md`）。2026-12-16 起复合问题（故障 + 质保 / 换新）会在上下文开头附【图关系事实】路径（详见 `notes/2026-12-16_graph-path-facts.md`）。但三分项权重（0.45 / 0.25 / 0.30）仍是 W6 手调的经验值，换语料就得重量；「电子专票什么时候能申请」这类没有实体可链的问题仍直接退回纯向量。
- **真实 LLM / embedding 端到端未持续验证**：自测以离线假 LLM 断言为主；`--ask` 在无密钥环境只跑通「检索正常 + 生成兜底」分支。
- 产品推荐为本地静态目录，未接产品库 / 知识库；下单 `create_order` 为本地占位，未接库存 / 支付 / 订单创建。
- 工具异常只做文本兜底，未接自动重试、人工坐席降级或排队队列。
- RAG 侧技术债：无 MMR 去冗余（#4）、实体消歧弱（#6，型号类仍可能误链）、阈值缝隙窄且 GraphRAG 权重未按新块重调（#8，`MIN_SCORE=0.30` 两侧是 0.295 与 0.304）。详见 `docs/rag-module.md` 第八节。（块内跨小节混杂已于 2026-12-19 分节硬切修复；短块抢占 top1 原证据 12/19 复测不复现；`build_context` ±3 偏差 12-16 修；无增量入库 12-17 修，需显式传 `incremental=True`；检索/向量化失败重试退避 12-18 修。）
- 早期 MCP Inspector 截图仅存于本地，未随本仓库入库。
- **可观测是进程内自研轻量实现，不是 OpenTelemetry**：不跨进程传播 trace 上下文、日志不落盘轮转；多实例部署需接 OTel / 日志采集器。`agent_api` 的 token 与费用是 `token_cost.estimate_tokens` 本地粗估（Span 标 `estimated=True`），不是官方 usage / 账单。
- **`docker compose up` 未验证**：`Dockerfile`、`docker-compose.yml`、`.dockerignore` 只做过 YAML 与结构静态自检；两环境均无 Docker 引擎，Windows 上装 Docker Desktop 属系统级安装未擅自执行。`.env` 被 `.dockerignore` 排除，运行时由 compose `env_file` 注入。
- **`agent_api` 真实路径未端到端验证**：离线自测全部注入假实现；云主机无密钥，Windows 有密钥但仓库停旧提交且未装 fastapi。非流式，无前端页面，无 A2A（均为 W7 顺延项）。
- **2026-12-22 云主机实测记录**：`python src/agent_api.py --serve` 启动正常，`GET /health` 返回 200 且带 `x-trace-id`；但 `POST /chat`（真实 `chat_with_llm` 路径，问「USB 扩展坞掉盘怎么办」）60 秒内未返回响应（客户端超时），原因未排查——云主机 `.env` 里的 `DASHSCOPE_API_KEY` 是否有效、出网是否可达均未验证。离线自测路径不受影响。
- **目录迁移后的启动方式**：入口都在 `src/`，用 `python src/xxx.py` 或 `python src/agent_api.py --serve`；`tests/` 依赖 `tests/conftest.py` 把 `src/` 插入 `sys.path`，在别处用 `-m` 启动需自行设置 `PYTHONPATH=src`。`uvicorn agent_api:app` 这类写法需加 `--app-dir src`（容器入口已改为 `CMD python src/agent_api.py --serve`）。
- **License 署名与历史**：`LICENSE` 的版权人写的是 GitHub 账号名 `DIJ726`（未使用真实姓名，改真实姓名只需改第一行）；提交历史里的试错 / 临时 workflow 提交未改写，原有 100 个历史提交原样保留。

## 许可证

本项目采用 [MIT License](LICENSE)（© 2026 DIJ726）。
