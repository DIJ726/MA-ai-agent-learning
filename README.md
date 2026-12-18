# MA-ai-agent-learning

八周 AI Agent 自学项目的练习与产物仓库：从 LLM 调用、ReAct 骨架、工具与记忆，到 MCP 自定义服务、LangGraph 工作流编排，再到多智能体协作与 RAG 知识库检索，按周推进并以离线自测验证。

> 密钥只从本地 `.env` 读取，不写入代码、笔记或提交记录；`.env` 已被 `.gitignore` 排除，不入库。

## 阶段进度

| 周次 | 主题 | 主要产物 |
|---|---|---|
| W1–W2 | LLM 调用、JSON / SSE、Token 成本、对话历史 | `chat_with_llm.py`、`stream_chat.py`、`token_cost.py`、`memory.py` |
| W3 | ReAct 骨架、Function Calling、工具路由 | `min_agent.py`、`tools.py` |
| W4 | MCP Server / Client、订单数据库桥接、知识库资源 | `mcp_hello_server.py`、`mcp_order_server.py`、`mcp_knowledge_server.py`、`mcp_db_tool.py`、`mcp_client.py` |
| W5 | LangGraph 状态机工作流编排 | `langgraph_min_graph.py`、`langgraph_intent_routing.py`、`langgraph_customer_service.py` |
| W6 | CrewAI 多智能体骨架、RAG 知识库检索、GraphRAG 对照、PDF 语料接入 | `crew_min_crew.py`、`crew_review_rework.py`、`crew_agent_tooluse.py`、`rag_retriever.py`、`langgraph_rag_service.py`、`graphrag_min_demo.py`、`scripts/make_pdf_corpus.py` |

## 目录结构

```
.
├── rag_retriever.py                # W6 切块 / 向量化 / 向量库 / 召回 / 重排 / 上下文拼接
├── langgraph_rag_service.py        # W6 检索作为独立节点的客服工作流（意图路由 + 未命中不调 LLM）
├── graphrag_min_demo.py            # W6 规则建图 + 实体链接 + 2 跳扩展（传统 RAG 对照 demo）
├── crew_min_crew.py                # W6 Agent/Task/Crew 最小骨架
├── crew_review_rework.py           # W6 评审 + 返工回路
├── crew_agent_tooluse.py           # W6 多智能体混编工具与记忆
├── langgraph_customer_service.py   # W5 客服工作流主脚本（意图路由 + 工具 + HITL + 兜底）
├── langgraph_intent_routing.py     # W5 意图识别 → 条件路由骨架
├── langgraph_min_graph.py          # W5 官方最小图跑通
├── min_agent.py / tools.py / memory.py   # W3 ReAct 骨架、工具注册表、记忆
├── mcp_*_server.py / mcp_db_tool.py / mcp_client.py  # W4 MCP 服务与桥接
├── chat_with_llm.py                # LLM 调用层（chat_completion / chat_json，含重试与兜底）
├── scripts/
│   └── make_pdf_corpus.py          # Markdown 语料 → 真实中文 PDF（chromium 无头打印）
├── notes/                          # 每日学习笔记
├── blog/                           # 阶段复盘博客草稿
├── docs/                           # MCP 调用链路存档、RAG 模块地图、PDF 语料源（corpus/*.md）
└── data/                           # 知识库语料（knowledge/*.md、生成物 *.pdf 不入库）与本地 SQLite 示例库（不入库）
```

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

## 运行方式

```bash
# 安装依赖
python -m pip install -r requirements.txt

# W5 客服工作流离线自测（分类 / 闲聊 LLM 注入假实现，不发起真实 HTTP）
python langgraph_customer_service.py

# W6 三条 RAG 入口（均为离线自测，最后一条另起对照打印）
python rag_retriever.py
python langgraph_rag_service.py
python graphrag_min_demo.py --compare

# 重建 PDF 语料（需要 chromium；产物被 .gitignore 排除）
python scripts/make_pdf_corpus.py
```

- 默认真实路径：分类 / 闲聊走 `chat_with_llm`，工具分派走 `tools.execute_tool`；需在 `.env` 配置 `DASHSCOPE_API_KEY`。
- 自测时通过 `ServiceDeps` 注入假分类器 / 假闲聊 / 假执行器，便于离线断言各分支与兜底。
- RAG 侧 `resolve_embedder('auto')` 有密钥走 DashScope，无密钥降级离线哈希向量（256 维）；`import` 阶段不读 `.env`。
- 自测固定用 `CORE_DOCS` 两份 md（22 块）做基线，**不做目录扫描**：`data/knowledge/` 追加语料不应把已量化的断言掀翻。

## W5 检查点对照

- [x] `langgraph_customer_service.py`：含意图路由 + 工具调用 + 人工确认的客服工作流跑通（离线 13 例断言通过）。
- [x] 画出一张 LangGraph 状态流程图（见上方 Mermaid 图，随本 README 入库）。

## W6 检查点对照

- [x] 多角色协作可运行：`crew_min_crew.py` / `crew_review_rework.py` / `crew_agent_tooluse.py` 均离线自测通过。**注**：用自研骨架实现，未安装官方 `crewai`（依赖过重、会升级既有 `mcp`/`httpx`），属等价达成而非原文形态。
- [x] RAG 对知识库 **PDF** 检索增强问答：2026-12-14 补齐。装 `pypdf 7.3.1`，`docs/corpus/after-sales-handbook.md` 经 `scripts/make_pdf_corpus.py` 生成 2 页中文 PDF（1238 字符，2 页），`load_document` 解析后进索引 → 全库 3 篇 / 39 块（md 22 + PDF 17）；问「USB 扩展坞掉盘怎么办」top1 = `after-sales-handbook.pdf#13`（0.348），问「电子专票什么时候能申请」top1 = `#16`（0.346），均被引用进上下文。**注**：PDF 是生成物、不入库，clone 后需先跑脚本；无 `pypdf` 或 PDF 缺失时自测会打印提示而不是判过。
- [~] 技术博客：`blog/2026-12-13_rag-customer-service-agent.md` 草稿完成并入库，**尚未发布到平台**（需本人账号操作）。

## W7 进度

计划原文（W7 段）所在桌面自 12/11 起离线，主题与逐日待办一直读不到，因此按「不凭主题名推断排期」的口径，改成逐日关闭已量化的遗留缺口：

- 12/14：W6 检查点②（PDF 检索增强）补齐 —— 装 `pypdf`、加 PDF 语料生成脚本、修康熙部首归一化。
- 12/15：`graphrag_min_demo` 规则抽取三处真实缺陷 —— 政策行数字串号（抽出过「8715天」）、PDF 品类质保表整句丢弃（扩展坞类 / 包类无政策）、故障实体完全缺失。
- 12/16：`graphrag_min_demo` 补「图路径事实」——复合问题（故障 + 质保 / 换新意图）在上下文开头附 `【图关系事实】`（`policy_intents` + `policy_facts`）；补「各类别 belongs_to 全品类」覆盖面边，让换新政策可达；修 `rag_retriever.build_context` 截断时多出 3 字符的预算偏差（预算 120 实测 123 → 严格 ≤ 120）。图规模 26 关系（原 21，+5 条类别→全品类），自测 19 → 23 组。详见 `notes/2026-12-16_graph-path-facts.md`。
- 12/17：`rag_retriever` 补**增量入库** —— `build_index(..., index_path=..., incremental=True)` 按文档 sha256 指纹比对，未变文档复用旧块与旧向量（embedding 0 次调用），改动文档只重embed该篇，删除文档即移除；`VectorStore.save/load_with_meta` 落盘 meta（向量化器签名 / 切块参数 / 文档指纹），旧索引缺 meta、损坏、切块参数或向量化器不一致时退回全量重建并写 `notes`。默认 `incremental=False`，旧调用行为不变。自测 10 → 13 组。详见 `notes/2026-12-17_incremental-index.md`。
- 12/18：`rag_retriever` 补**失败重试退避** —— `DashScopeEmbedder.embed` 每批请求遇 429 / 5xx 或 httpx 超时、网络错误时归为 `TransientError`，按 `RetryPolicy`（默认 3 次，0.5s → 1.0s 指数退避，封顶 4s）重试，400/401 等永久错误当场抛不重试；`answer_with_rag` 检索阶段抛错降级为「【检索暂时不可用】…」且不调 LLM，不再整轮抛错。`transport` / `sleep` 可注入，自测 13 → 14 组。详见 `notes/2026-12-18_retry-backoff.md`。

## 已知边界与遗留

- **PDF 语料依赖 chromium**：PDF 是生成物、不入库，重建要本机有 `chromium` / `chrome`；换机器或字体不同，文本层可能带康熙部首（载入侧已做归一化兜底）。
- **PDF 文本层保留视觉换行**：句子会被行尾切断，未做跨行合并；对 180 字符切块影响有限，但短句场景需要留意。
- **图增强的偏向没被完全消掉**：2026-12-15 补了故障实体（`extract_faults`）、修了政策抽取串号、并让类别实体的块不参与邻近度加分，故障类与选购类问题的 top1 都回到了正确块（详见 `notes/2026-12-15_graphrag-fault-entities.md`）。2026-12-16 起复合问题（故障 + 质保 / 换新）会在上下文开头附【图关系事实】路径（详见 `notes/2026-12-16_graph-path-facts.md`）。但三分项权重（0.45 / 0.25 / 0.30）仍是 W6 手调的经验值，换语料就得重量；「电子专票什么时候能申请」这类没有实体可链的问题仍直接退回纯向量。
- **真实 LLM / embedding 端到端未持续验证**：自测以离线假 LLM 断言为主；`--ask` 在无密钥环境只跑通「检索正常 + 生成兜底」分支。
- 产品推荐为本地静态目录，未接产品库 / 知识库；下单 `create_order` 为本地占位，未接库存 / 支付 / 订单创建。
- 工具异常只做文本兜底，未接自动重试、人工坐席降级或排队队列。
- RAG 侧技术债：短块抢占 top1（`#0` 目录导语）、块内跨小节混杂（`#9`）、无 MMR 去冗余。详见 `docs/rag-module.md` 第八节。（`build_context` 的 ±3 字符预算偏差已于 2026-12-16 修复；无增量入库已于 2026-12-17 修复，需显式传 `incremental=True`；检索/向量化失败无重试退避已于 2026-12-18 修复。）
- 早期 MCP Inspector 截图仅存于本地，未随本仓库入库。
