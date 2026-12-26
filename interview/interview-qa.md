# 面试话术三题（W8 周六 12/26）

> 用法：每题先背「30 秒版」；面试官追问时再按「展开 → 项目证据 → 追问」往下讲。
> 所有数字、文件名、常量都来自本仓库真实代码 / 离线自测输出；没做过、没验证的写在每题「底线 / 别这样说」里，不编。
> 配套：`resume/README.md`（简历项目栏）、`resume/jd-mapping.md`（19 条要求逐条证据）。

## 速答卡（进面试前 1 分钟看这个）

| 问题 | 一句话主线 | 我的项目证据 |
|---|---|---|
| 为何选 LangGraph？ | 先手搓过 ReAct 才用框架；要的是状态持久化、条件路由、可中断的人工确认，把「一条直线函数」变成可观测、可恢复的图 | `langgraph_customer_service.py`（10 节点 / 3 处条件边 / `interrupt()` + `Command(resume=...)`，13 例断言）、`langgraph_rag_service.py`（检索与生成拆节点，未命中不调 LLM，14 例断言） |
| MCP vs 传统 function call？ | 不是替代关系、不在同一层：function calling 是模型表达「要调哪个工具」，MCP 是工具怎么被发现和调用的开放协议（Host / Client / Server，JSON-RPC） | W3 `tools.py` 进程内注册表；W4 `mcp_order_server.py` + `mcp_client.py` + `mcp_db_tool.py` 桥接；`mcp_knowledge_server.py` 的 Resource / Prompt |
| RAG 如何优化召回？ | 分环节治：切块 → 查询 → 召回 → 重排 → 阈值 → 评估；每改一项用固定语料回归 | 分节硬切、字面覆盖度重排、阈值过滤 + 未命中不调 LLM、增量索引、PDF 部首归一、GraphRAG 对照 |

---

## 一、为何选 LangGraph？

**30 秒版**

「我不是一上来就用框架的。第三周先手写了 ReAct 循环 `min_agent.py`，循环、状态、工具分派都是自己写的；到第五周做客服工作流时，有三个需求手写会越写越乱：多轮会话要按用户隔离并持久化、不同意图要分流到不同处理节点、下单前要停下来等人工确认再继续。LangGraph 的 StateGraph 把状态、节点、条件边显式写出来，checkpointer 按 `thread_id` 存快照，`interrupt()` 能在节点里暂停、人工决定后用 `Command(resume=...)` 从断点恢复，所以选它。另外我把直线函数版 `answer_with_rag` 也留着了——只有一条链的时候不需要上图。」

**展开：我对比过什么**

| 方案 | 适合 | 在我们客服场景的短板 |
|---|---|---|
| 手写循环 / if-else（W3 `min_agent.py`，411 行） | 单轮工具调用、逻辑简单、零依赖 | 意图路由散在 if/else；挂起等人工要自己存状态；每轮轨迹不可视 |
| 线性链（纯函数编排，如 `answer_with_rag`） | 固定顺序「召回→重排→拼接→生成」 | 分支、循环、中断恢复写起来别扭 |
| 多智能体框架（AutoGen / CrewAI） | 多个角色对话、分工协作 | 客服是「一个主流程 + 几个分支」，不需要角色对话；官方 `crewai` 没装，W6 是按 CrewAI 的四个抽象手写的 `crew_min_crew.py`（Agent / Task / Crew / sequential Process）、评审返工 `crew_review_rework.py`、多智能体工具与记忆 `crew_agent_tooluse.py` |
| **LangGraph**（1.2.24） | 有状态、带分支 / 循环、需要持久化与人工介入的工作流 | 概念多、有学习成本；普通直线流程不值得上 |

**LangGraph 的核心概念，用项目代码说**

- **State**：`CustomerState(TypedDict)` 14 个字段（`user_input / intent / reply / history / turns / steps / route_note / decision ...`），跨节点、跨轮共享。
- **Node**：纯函数，读 state 返回要合并进 state 的字段更新（`_build_nodes(deps)`）；LLM 与工具通过 `ServiceDeps` 闭包注入，离线自测注入假实现就能跑。
- **Edge**：固定边 `add_edge` + 条件边 `add_conditional_edges` 三处——`route_empty`（空输入直接 `empty_node`，不分类不调工具）、`route_by_intent`（四类意图分流，未知兜底闲聊）、`route_confirm`（批准才下单，其余一律拒绝）。
- **Checkpointer**：`MemorySaver()`，`config={"configurable": {"thread_id": ...}}`；同线程多轮累积、新线程隔离，`snapshot()` / `get_state()` 能读回快照。
- **Human-in-the-loop**：`confirm_node` 里 `decision = interrupt({"action": "confirm_order", "summary": summary})`；首次 `invoke` 返回带 `__interrupt__` 暂停，人工 `resume("approve" / "reject")` 走 `Command(resume=...)`，从 `interrupt()` 处继续。

**项目证据（可当场打开）**

- `src/langgraph_customer_service.py`（752 行）：10 个节点（normalize / classify / order_node / product_node / chat_node / empty_node / confirm_node / approved_node / rejected_node / finalize）、3 处条件边；**13 例离线断言**（注入假 LLM，订单走本地 SQLite），覆盖查单、列单、推荐、闲聊线程隔离、未知单号、分类降级关键词、快照持久化、下单中断、批准、拒绝、空输入、查单异常、下单失败兜底。
- `src/langgraph_rag_service.py`（752 行）：**14 例离线断言**；检索节点先把 `retrieved / context / citations / candidate_count` 落进 state，条件边 `route_retrieve` 决定去 `answer_node` 还是 `no_hit_node`；未命中时 `llm_calls == 0`（断言过：不花钱、不编造）。
- `src/langgraph_intent_routing.py`、`src/langgraph_min_graph.py` 是 W5 前两天的骨架。

**两个容易踩的点（面试加分）**

1. **默认 reducer 是覆盖合并，不是追加**：每次 `invoke` 显式传入的字段会盖掉快照里的值——如果把空的 `history / turns` 也传进去，历史就被清空了。所以每轮只传 `user_input`，`history / turns` 由节点从快照恢复后再累积（`langgraph_customer_service` 自测断言 t1 三轮 `turns=3`、`history` 6 条）；`langgraph_rag_service.normalize_node` 里还要把 `steps / llm_calls` 显式清零，否则上一轮的链路会叠上来（自测断言 t1 两轮 `turns=2`、`history` 4 条、`steps.count('normalize') == 1`）。
2. **`interrupt()` 恢复时，节点是从函数开头重新跑，不是从 interrupt 那一行续**（官方文档写明「中断或重试后，受影响的节点会从函数开头重跑，暂停前的副作用会再执行一遍」）：所以 interrupt 前面不能放有副作用的操作。我的 `confirm_node` 前面只拼了一个 `summary` 字符串，真正的 `create_order` 放在批准分支的 `approved_node` 里——拒绝分支不会误下单，批准失败也只在 `approved_node` 里判；中断期间快照里 `decision`、`reply` 都还没落盘（有断言）。

**追问与答**

- **LangGraph 和 LangChain 什么关系？** → LangGraph 是独立的工作流编排库；仓库只装了 `langgraph`（1.2.24，会带出 langchain-core），没用 LangChain 的 Chain / Agent 封装。
- **还有哪些高级用法？** → 我知道有 subgraph、Send 并行、durability 模式、time travel（`get_state_history`），但这些我没在项目里用过，不敢说会。（如实）
- **生产上能用 MemorySaver 吗？** → 不行，进程内存，重启就丢。生产要换持久化 checkpointer（Postgres / Redis 后端），节点还要保证幂等——因为节点可能重跑。这是项目里写明的边界，我没做过生产部署。
- **为什么不用多智能体？** → 场景不需要。客服主路径是一个状态机；我在 W6 手搓过多智能体三件套（顺序编组、评审返工回路 `max_reworks=1`、工具越权拦截），更清楚它的代价。
- **为什么不用 CrewAI 官方库？** → 当时依赖重、云主机装包受限，手写一遍更能讲清原理；官方库我没有实际用过。

**底线 / 别这样说**

- 不说「精通 LangGraph」「用 LangGraph 做过生产项目」；准确说法是「在个人项目里用 LangGraph 1.2 写了两个带 checkpointer 和 interrupt 的状态工作流」。
- 不说「端到端跑过真实 LLM 的客服工作流」：离线自测全部注入假实现；RAG 的真实 key 路径只在 W6 跑过一次单条问答（Windows 本机）。

---

## 二、MCP vs 传统 function call？

**先纠偏（30 秒版）**

「我觉得它俩不是替代关系，不在同一层。Function calling 是模型侧的能力：模型根据工具描述决定输出『调哪个工具、传什么参数』；MCP 是工具侧的开放协议：工具怎么被发现、怎么调用、跨进程怎么传，规定了 Host、Client、Server 三个角色和 tools / resources / prompts 几种原语，消息走 JSON-RPC。应用完全可以模型照常走 function calling，底下工具通过 MCP 连到外部 Server——我项目里就是这么桥接的。」

**对比表**

| 维度 | 传统 function calling（本地工具） | MCP |
|---|---|---|
| 解决什么 | 模型怎么说「我要调工具」 | 工具怎么被标准化地暴露、发现、调用 |
| 工具住在哪 | Agent 同进程，代码里写死的函数 | 独立 Server 进程或远程服务 |
| Schema 怎么给模型 | 每次请求把工具 JSON Schema 放进 `tools` 参数 | Client 先 `list_tools` 动态发现 name / description / inputSchema，再 `call_tool` |
| 能力形态 | 基本只有函数（tool） | 三种：Tools（模型决定调）/ Resources（应用决定喂上下文）/ Prompts（用户选模板） |
| 跨语言 / 跨宿主复用 | 差，和当前应用绑定 | 好，同一个 Server 可以给 IDE、桌面客户端、自己写的 Agent 用 |
| 多出来的成本 | 进程内函数调用，几乎零额外开销 | 多一次协议 / 进程边界；要处理连接生命周期、并发、异步衔接 |
| 安全关注点 | 应用代码自己兜 | 规范要求用户知情同意；Host 仍要自己做工具白名单、只读账号、参数校验，第三方 Server 不能盲信 |
| 典型场景 | 小项目、工具 2–3 个、同一团队、追求最低延迟 | 工具由别的服务 / 团队提供、要复用、要接数据资源与模板、工具生态 |

**我项目里的两条路**

- **W3 传统工具（进程内）**
  - `tools.py`：`@dataclass Tool(name, description, parameters, func)` + `TOOL_REGISTRY`（`calculator`、`get_current_time`）+ `execute_tool(name, args)` 按名分派；`list_tool_schemas()` 输出 OpenAI 兼容的 `{"type": "function", "function": {...}}`。
  - 安全：`calculator` 不用 `eval`，用 AST 白名单，只放行数字常量和 `+ - * / // % **` 及一元正负号；`__import__('os').system('echo hi')` 这类会被拒（自测有断言）。
  - **如实边界**：仓库里的「function calling」落的是 **ReAct 文本协议**——system prompt 约束模型输出 `Action / Action Input`，Agent 解析后分派；`chat_with_llm` 没把 `tools` 字段传给模型端点、没接原生 `tool_calls`。schema 已按原生格式写好，原生联调没做。
- **W4 MCP**
  - `mcp_order_server.py`：`MCPServer("order-db")`，`@server.tool()` 装饰 `get_order(order_id)` / `list_orders(customer, status, limit)`；SQL 全部 `?` 占位符参数化、只读、不暴露任意 SQL；支持 `stdio` 和 `streamable-http`（`127.0.0.1:8768`）。
  - `mcp_knowledge_server.py`：把知识库暴露成 Resource（`knowledge://agent-guide` 的 markdown 文本 + PDF 二进制 blob）和 Prompt（`knowledge_qa` / `order_insight` 两个模板）——这两类东西是 function call 表达不了的。
  - `mcp_client.py`：`Client(server)` 内存直连或 `Client("http://127.0.0.1:8768/mcp")`；`list_tools()` 发现、`call_tool()` 调用。自测实测发现 2 个工具，`get_order("SO-20261101")` 返回张伟 / 机械键盘 K87 / ¥329.00 / 已完成。
  - `mcp_db_tool.py`：把 MCP 工具桥接回 Agent 的 `TOOL_REGISTRY`，**对 ReAct 循环透明**——描述运行时从 `list_tools()` 拉（取 docstring 首行，发现失败回退内置描述），func 内部通过 MCP Client 调用，异常兜成错误文本。
  - `mcp_hello_server.py`：最小 hello server（`greet` / `add`，端口 8767）。三个 Server 端口 8767 / 8768 / 8769。
  - 实测：MCP Inspector 连过 `order-db`（STDIO，MCP 2025-11-25），调 `get_order(SO-20261101)` 返回张伟订单；文本存档在 `docs/`，截图在 Windows 本机、未入库。

**踩过的坑 / 真实代价（如实）**

- **同步 / 异步**：ReAct 循环和 `Tool.func` 是同步签名，MCP Client 是协程 → `_run_async`：当前线程没有 running loop 就 `asyncio.run`；已有 running loop 就丢到独立线程开新 loop 跑（否则嵌套 `asyncio.run` 报错）。
- **每次调用新建一次 `Client` 会话**（`async with Client(...)`），没做长连接池；工具 2 个、低频没问题，量大就是开销。
- **参数 schema 是桥接层内置手写的**，只有描述是动态发现的，没有从 `inputSchema` 自动生成。
- **可信边界在 Host**：协议说用户同意，但工具白名单还得自己做。我在 `crew_agent_tooluse.py` 做过越权拦截：角色只授权 `get_current_time`，模型硬要调 `calculator` → 记进 `blocked`，不执行（6 例自测里有专门一条）。

**追问与答**

- **MCP 怎么通信？** → 官方规范：JSON-RPC 2.0；Host（LLM 应用）里每个 Server 一个 Client；Server 暴露 tools / resources / prompts，Client 侧还可以提供 sampling / roots / elicitation；传输有 stdio（本地子进程）和 Streamable HTTP（远程）。
- **什么时候不用 MCP？** → 单应用 + 2 个简单工具（`calculator` / `get_current_time` 就留在进程内没拆 Server）；对延迟极敏感；拆出去只多故障点和调试成本。
- **MCP 能代替 function calling 吗？** → 不能。模型那一步还是要靠 function calling / 结构化输出产生调用意图；MCP 管的是「工具注册与传输」。
- **怎么防 MCP 工具被滥用？** → 最小权限（只读、不给写库工具）、参数化 SQL、Host 白名单与审计（`observability.py` 有 trace）、第三方 Server 审代码 / 隔离。

**底线 / 别这样说**

- 不说「熟悉 MCP 源码 / 精通」；说「用官方 Python SDK `mcp` 2.3.0 写了 3 个 Server（hello / order-db / knowledge-base）、1 个 Client 和 1 个桥接层」。
- 不说「HTTP 模式做过生产验证」：主要跑的是内存直连自测，HTTP 只是留了入口。
- 不说「做过鉴权 / 多租户 MCP」。

---

## 三、RAG 如何优化召回？

**30 秒版**

「我会先把『召回差』拆成是哪一环的问题：切块把答案切丢或切混了、查询说法和文档对不上、向量召回漏了、重排把对的压下去了、阈值卡错了。对应到我的项目，我做了六件事：按 Markdown 小节硬切、重排加字面覆盖度、阈值过滤且没命中不调 LLM、文档指纹增量入库、PDF 康熙部首清洗、以及一个 GraphRAG 对照 demo。每改一项都用固定语料回归，所以有前后数字，不是凭感觉。」

**基线链路（数字都是实际跑的）**

- **切分** `chunk_text`：先按 Markdown 标题硬切成小节（块不跨节），小节内按 180 字符断句、`overlap=60`、优先句末断，续块自动补所属小节标题；无标题文档（PDF）退化成线性切。`CHUNKER_VERSION = 'section-v2'` 写进索引 meta。
- **Embedding**：离线 `HashingEmbedder`（英文数字词 + 中文单字 + 中文双字，md5 带符号哈希 → 256 维 → L2 归一化，`hashing-ngram-256`）；真实 `DashScopeEmbedder`（`text-embedding-v3`，1024 维，`text_type` 区分 query / document，`max_batch=10` 分批，超时 / 429 / 5xx 重试 3 次、0.5s→1.0s 退避、封顶 4s，4xx 不重试）。`resolve_embedder('auto')` 有 key 走 DashScope、没 key 降级离线。
- **召回**：`VectorStore` 暴力余弦 top_k=6（实测 core 16 块建索引 0.0025s、单次检索 0.0004s；全库 33 块建索引 0.0059s；换 Chroma / FAISS 只改这个类）。
- **重排**：`rerank` 的 score = 0.6·向量余弦 + 0.4·查询覆盖度，保留 top_n=3。向量近但答非所问的会被字面项压下去；问型号、价格这类可以把 alpha 调大偏字面。
- **拼接**：`build_context` 按 600 字符预算裁剪，每块带 `[1] doc#idx` 编号；回答强制用 `[编号]` 标来源。
- **阈值**：`min_score=0.15` 放在图的 `retrieve_node` 里做业务判断（检索层永远返回 top_k，是正确行为）；低于阈值直接 `no_hit_node`，不调 LLM。
- **兜底**：空召回不调 LLM、检索异常回可读话术、生成异常回原始检索资料；`RAG_SYSTEM_PROMPT` 规定只依据检索资料，资料里没有就说没有、不要编。

**实际做过的优化 + 前后对比**

1. **分节硬切**（修「块首标题和正文对不上」）：旧线性切块 top1 是错位块——「售后质保」top1 是挂着「笔记本内胆包」标题的 `#10`（0.512），改后是正确小节 `#7`（0.527）；「短期记忆和长期记忆」从混进「常见边界」的 `#9`（0.538）变成 `#6`（0.605）；「显示器支架承重」`#7` 0.572 → `#4` 0.647。core 语料 22 → 16 块，全库 39 → 33 块。
2. **重排加字面覆盖度**：自测构造「向量近但跑题」的候选，`alpha=0.6` 能把精确块置顶，`alpha=1`（纯向量）置顶的是错的——证明这一步有用。
3. **阈值 + 未命中不调 LLM**：`langgraph_rag_service.py` 断言空召回 / 全被阈值挡下时 `llm_calls == 0`；宁可回「没检索到，说具体点或转人工」，不让模型硬答。
4. **增量入库**：按文档 sha256 指纹比对，没改的文档复用旧块旧向量；embedder 签名、切块参数、`CHUNKER_VERSION` 任一变了，或旧索引缺 meta，就退回全量重建并把原因写进 notes，不静默复用错向量。
5. **PDF 文本清洗**：chromium 打出来的中文 PDF 文本层会把「支 / 手」写成康熙部首码位（U+2E80–U+2FDF），1238 个字符里 109 个；`_normalize_pdf_text` 只对这些码位做 NFKC，处理后 0 残留。不整段 NFKC（会改全角标点、把切块基线打漂）。
6. **GraphRAG 对照**（`graphrag_min_demo.py`，968 行）：规则抽 25 个实体 / 26 条关系，查询时实体链接 → 2 跳扩展；分数 = 0.45 向量 + 0.25 覆盖度 + 0.30 图邻近度。补「类别种子 → 成员产品」逆向 1 跳后，「内胆包怎么选尺寸」产品块 0.222 → 0.372 回到 top1；「机械键盘多少钱」0.303 → 0.438。**但这是教学对照 demo**：规则抽取会有实体误链，阈值 0.30 夹在「换新政策」0.304 和无关最高 0.295 之间只差 0.009，权重还是手调的。

**知道但还没做的优化（被追问就说没做）**

- **查询侧**：query 改写 / 规范化（口语 → 关键词）、多查询或子问题拆解、HyDE（先让模型写假设答案再检索，有成本和跑偏风险）。
- **召回侧**：混合检索（BM25 关键词 + 向量，RRF 融合），对型号、价格、专有名词特别有用；metadata 过滤（按文档 / 型号）；parent-child（小块召回、返回所属小节全文）。
- **重排侧**：交叉编码器 reranker 替换启发式；MMR 去冗余——试过 `lam=0.7` 的探针，会误伤「内胆包怎么选尺寸」这类选购问题，所以没上线，记成技术债。
- **阈值**：0.15 是对离线哈希词面向量调的——相关问题约 0.27–0.65，无关 0.10–0.18，但 0.156–0.184 还有少量噪声会漏过，偏松；换真实 embedding 必须重测，不能当线上结论。
- **评估**：现在是「固定小语料 + 离线断言 + 手写对照表」，没有标注集，没算 Recall@k / MRR / NDCG，也没用 RAGAS 类自动评测。
- **工程**：向量库是暴力检索（几千块以上要上 ANN / HNSW）；索引默认进程内建、`data/rag_index.json` 还没生成入库；PDF 视觉换行未合并。

**追问与答**

- **怎么衡量召回变好了？** → 固定问题集 + 标准答案块（gold chunk），看 Recall@k / MRR 和未命中率，端到端看引用是否命中。我现在只有小规模人工对照，承认不足。
- **为什么 180 / 60？** → 实测 + 调出来的：小节本身 ≤180 字符就整节成块；改成 120 / 40 时 core 变 11 块。太大档案混主题，太小丢上下文；续块补标题就是给小块补上下文。
- **为什么自己写向量库 / embedding，不用 Chroma、FAISS？** → 云主机 venv 没装，自测要离线可复跑；接口按 `add / search / save / load` 对齐，换库只改 `VectorStore`。真实 embedding 路径 W6 在 Windows 本机跑过一次：1024 维、单次 22 条报 HTTP 400、按 10 条分批通过；单条问答答出「机械键盘 K87 ¥329.00 [1]」并引用 3 条（当时还没改分节切块）。
- **RAG 怎么防幻觉？** → 只依据资料 + 没资料就说没有 + `[编号]` 引用 + 阈值 + 空召回不调 LLM + 检索失败不编答案。
- **GraphRAG 和 RAG 什么区别？** → 多了图：实体关系抽取、实体链接、邻居扩展 / 多跳；适合关系型、多跳问题；代价是建图成本和质量。我做了最小 demo 并跟普通 RAG 对照过。

**底线 / 别这样说**

- 不写「熟悉 RAGAS / 精通向量数据库 Milvus、FAISS」；准确说法是「手写过一遍最小 RAG 链路，带离线自测和前后对照」。
- 不说「线上评测过召回率」；0.15 阈值和哈希向量的数字都来自离线小语料。

---

## 四、通用红线 & 面试前自检

**被问住时**

- 「这块我没实际做过。我的理解是……（按原理讲）；如果放进项目，我会先用……验证。」
- 不硬编数字，不说「精通 / 熟练掌握」。

**绝对不要说的（和 `resume/jd-mapping.md` 红线一致）**

- Docker 实跑 / 生产部署 / 上线 / 高并发；官方 CrewAI 或 LangChain Agent；Milvus / FAISS / pgvector；RAGAS 自动评测；A2A 委派；Cursor 实操；「独立开发过多智能体销售系统」。

**开讲前可复跑（离线，不需要密钥）**

```bash
python -m pytest tests -q
python src/langgraph_customer_service.py
python src/langgraph_rag_service.py
python src/rag_retriever.py
python src/mcp_db_tool.py
python src/mcp_client.py
python src/graphrag_min_demo.py --compare
```

**参考资料（不是项目产物，复习可查）**

- MCP 架构：<https://modelcontextprotocol.io/docs/draft/learn/architecture>
- MCP 规范（2025-11-25）：<https://modelcontextprotocol.io/specification/2025-11-25/index>
- LangGraph Checkpointers：<https://docs.langchain.com/oss/python/langgraph/checkpointers>
- LangGraph Interrupts：<https://docs.langchain.com/oss/python/langgraph/interrupts>
- AWS：真实 RAG 排障（召回不到怎么办）：<https://aws.amazon.com/blogs/machine-learning/from-rag-to-fabric-lessons-learned-from-building-real-world-rags-at-genaiic-part-1/>
