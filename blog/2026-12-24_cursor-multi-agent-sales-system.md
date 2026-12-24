# 用 Cursor 从零开发多智能体销售系统

> 博客草稿 · 2026-12-24 · 第 8 周（项目收尾）产物（计划口径第 3 篇发布稿，仓库内第 4 篇）
> 目标平台：掘金 / 知乎（发布时任选其一）。标题沿用八周计划原文；代码素材来自本人 8 周 AI Agent 学习计划第 3–6 周的真实练习代码，仓库 `E:\VSagent\DY`，远程 `DIJ726/MA-ai-agent-learning`。

---

> **先交代两句，免得读者被标题误导**
> 1. **本机并没有安装 Cursor**（`notes/2026-11-09_cursor-modes-refactor.md` 里写着「你电脑上目前没装 Cursor」）。所以本文不是 Cursor 实操录屏，也没有 Cursor 界面截图；Cursor 相关部分是照官方文档的三种模式（Chat / Composer / Agent）写的操作路线和可直接粘贴的提示词，下面的代码本身是用 Python 直接写出来的。
> 2. **仓库里没有一个带线索管理 / CRM 的「销售系统」成品。** 真实落地的是可离线自测的通用组件：LLM 调用层、工具注册表、MCP 订单库、LangGraph 客服工作流、CrewAI 风格多智能体三件套（代码里的示例角色是「研究员 → 撰稿人 → 评审」）和 RAG 知识库。本文把这套组件映射到「销售系统」的角色分工上，逐段给出真实代码与离线自测输出；哪些是已实现、哪些只是设计映射，第十节逐条写明。

## 一、先想清楚：销售系统里哪些活才值得拆成多个 Agent

一提到「多智能体销售系统」，很容易上来就画五个角色：获客 Agent、跟进 Agent、报价 Agent、成交 Agent、售后 Agent。但我第 5 周先做的是一个**单 Agent 客服工作流**（`langgraph_customer_service.py`），一条图就把查订单、推荐产品、闲聊、下单确认全包了：

| 客户说什么 | 意图 | 处理 |
|---|---|---|
| 「帮我查 SO-20261101」 | `order_query` | 走 MCP 订单工具查 SQLite |
| 「推荐个办公键盘」 | `product_recommend` | 本地静态产品目录 |
| 「你好」 | `chitchat` | LLM 应答，异常回固定话术 |
| 「帮我下单一个 K87」 | `order_create` | `interrupt()` 暂停，等人工确认才继续 |
| 空输入 / 工具抛异常 | — | 直接拦下或回可读错误话术，不误报成功 |

这些活**共用一个上下文、一套工具、一条直线流程**，拆成多个 Agent 只会多出消息传递和状态同步的成本。到第 6 周才拆，是因为出现了两种单 Agent 不好处理的情况：

- **产出需要另一个角色审核、打回重写**（自己审自己看不出问题）；
- **不同角色的工具权限和记忆应该隔离**（不是每个角色都该能下单、都能看到全部历史）。

放到销售场景里，映射关系是这样：

| 销售场景角色 | 对应仓库里真实存在的东西 | 状态 |
|---|---|---|
| 销售顾问（接待、推荐、查单、下单） | `langgraph_customer_service.py` 状态图 + MCP 订单工具 | 已实现（下单为占位，未接真实库存 / 支付） |
| 产品 / 售后知识助手 | `rag_retriever.py` + `langgraph_rag_service.py` | 已实现（离线哈希向量自测；真实 embedding 未持续验证） |
| 评审主管（把关话术与承诺） | `crew_review_rework.py` 的 `ReviewCrew` | 已实现为通用回路；示例场景是撰稿评审，不是销售话术评审 |
| 多角色编组（权限与记忆隔离） | `crew_min_crew.py`、`crew_agent_tooluse.py` | 已实现为通用骨架；示例角色是研究员 / 撰稿人 |
| 线索管理、客户画像、外呼、CRM | — | **没有做** |

## 二、Cursor 的三个模式各管一段

`notes/2026-11-09_cursor-modes-refactor.md` 里整理过官方文档的三种模式，放到这个项目里是这样分工的：

| 模式 | 干什么 | 本项目的对应任务 |
|---|---|---|
| **Chat**（`Ctrl+L`） | 侧边栏问答，解释代码、小修小补 | 「解释一下 `parse_react_step` 怎么解析 ReAct 文本」「这个报错是什么意思」 |
| **Composer**（`Ctrl+I`） | 跨文件一次生成 / 修改多个文件 | 「把 LLM 调用从 `weather_assistant.py` 抽到 `chat_with_llm.py`」——这是第 2 周真实做过的重构，文件从 35086 字节降到 32434 字节，净减约 2.6KB 重复代码 |
| **Agent** | 给一个目标，自己读文件、改代码、跑命令、看报错再改 | 「跑 `python src/crew_review_rework.py`，把失败断言对应的逻辑修好，不许改断言」 |

真正决定 AI 写出来的代码能不能用的，是提示词里有没有写清三件事——**输入输出契约、仓库既有风格约束、验收命令**。本项目里给 Cursor 的提示词都按这个模板写：

```text
在 crew_min_crew.py 里加 ReviewCrew：生产链按 sequential 产出成稿后，由评审角色审阅，
回复以 APPROVED 或 REWORK 开头；REWORK 时把「上一版成稿 + 评审意见」打回末位生产任务重写，
最多返工 max_reworks 次（默认 1），到上限仍未通过就交付最后一版并标注未通过。
约束：沿用 Agent / Task dataclass 与 llm 可注入约定；LLM 抛异常转可读话术，不中断整条链路；
评审回复格式无法识别时兜底放行并在备注里标注原因；import 本模块不读取 .env。
验收：python crew_review_rework.py 退出码 0，覆盖一次通过 / 返工后通过 / 达上限交付 / 评审异常兜底。
```

这段基本就是 `crew_review_rework.py` 文件头注释的展开。**先写清验收命令，再让 AI 动手**，比事后让它「顺便补个测试」可靠得多。

## 三、地基：LLM 调用层

不管单 Agent 还是多 Agent，最后都要落到一次 chat completion。`chat_with_llm.py` 是第 2 周抽出来的公共层：

- `chat_completion(messages)`：普通对话，带 `retry`（失败重试）和 `timed`（超时）两个装饰器；
- `chat_json(messages)`：要求模型返回 JSON，最多重试 `DEFAULT_JSON_RETRIES = 3` 次，解析失败就降级成普通对话，不让上层拿到半截 JSON；
- `chat_stream(messages)`：流式输出（第 2 周 SSE 用）；
- `load_env()`：手写解析仓库根目录的 `.env`，不额外装 `python-dotenv`。

密钥只从 `.env` 读：`.env` 在 `.gitignore` 第一组里，代码、笔记、提交记录里都不出现真实 Key。默认模型 `qwen-plus`，走千问 OpenAI 兼容接口。

## 四、给 Agent 装上工具：tools.py + min_agent.py

`tools.py` 用一个 `Tool` dataclass 描述工具：`name`、`description`（模型据此判断何时调用）、`parameters`（JSON Schema）、`func`。注册表里目前两个真实工具：

```python
TOOL_REGISTRY: dict[str, Tool] = {
    "calculator": Tool(
        name="calculator",
        description="计算算术表达式，支持 + - * / // % ** 和括号、一元正负号。需要数值计算时使用，不要自己心算。",
        parameters={...},  # expression: string
        func=calculator,
    ),
    "get_current_time": Tool(
        name="get_current_time",
        description="查询当前北京时间（年-月-日 时:分:秒 + 星期）。需要知道现在几点、今天日期时使用。",
        parameters={},  # 无参工具：parameters 为空字典
        func=get_current_time,
    ),
}
```

计算器不是 `eval`，是 `ast.parse` 之后只放行白名单运算符的递归求值，函数调用、属性访问一律拦下（`notes/2026-11-18` 有记录）。`execute_tool(name, arguments)` 按名分派，遇到未知工具返回可读提示：

```text
未知工具: not_a_tool。可用工具: calculator, get_current_time
```

`min_agent.py` 是最小 ReAct 循环。system prompt 约定模型输出文本协议：

```text
Thought: <分析现状，推理下一步>
Action: <工具名>
Action Input: <JSON 参数，例如 {"expression": "128 * 46"}>

信息足够时直接终止：
Thought: <确认信息已足够>
Final Answer: <最终回答>
```

`parse_react_step(text)` 解析这三段，`ReActAgent` 把工具结果作为 Observation 回填，`DEFAULT_MAX_STEPS = 5` 防死循环；`llm` 可注入，自测时喂假回复，不消耗真实 token；接记忆模块后，`run` 前从长期记忆召回相关事实，问答写入短期滑动窗口。自测尾部输出：

```text
记忆接入 OK：短期 4 条；长期召回已进上下文

工具路由自测通过。
```

## 五、接上订单库：MCP

销售顾问要查单，不能让模型直连 SQLite。第 4 周把订单表包成了 MCP Server：

- `mcp_order_server.py`：用官方 Python SDK `mcp`（2.3.0）暴露 `get_order` / `list_orders` 等工具，底层是本地 SQLite；
- `mcp_client.py`：Client 连上 Server，先 `list_tools` 发现工具再 `call_tool`；
- `mcp_db_tool.py`：用同步函数包住异步 MCP 调用，把订单工具注册进 `TOOL_REGISTRY`，ReAct Agent 就能直接调。

接进 Agent 后的真实输出：

```text
Final Answer: SO-20261101 是张伟的机械键盘 K87，¥329.00，状态已完成。

MCP 订单工具接入 Agent 自测通过。
```

## 六、LangGraph：把接待流程画成状态图

`langgraph_customer_service.py`（752 行）用 LangGraph 1.2 的 `StateGraph` 编排：

```text
START → normalize → 判空? ─是→ empty_node（不分类不调工具）→ finalize → END
                 └─否→ classify（LLM 判意图，失败降级关键词）
                        ├─ order_query      → order_node   MCP 查单
                        ├─ product_recommend→ product_node 本地静态目录推荐
                        ├─ chitchat         → chat_node    LLM 应答，异常固定话术
                        └─ order_create     → confirm_node  interrupt() 人工确认
                                                 ├─ approve → approved_node 占位下单
                                                 └─ 其他    → rejected_node 取消
```

几个当时踩出来的细节：

- **`interrupt()` 不会自动放行**：首次执行到 `confirm_node` 图暂停，返回值里是 `__interrupt__`，人工用 `Command(resume=decision)` 恢复；条件边 `route_confirm` 只有批准才走 `approved_node`，**非批准一律按拒绝处理**。
- **工具异常统一 `_safe_invoke`**：查单 / 推荐 / 下单任一工具抛错，转成可读错误话术。下单失败回「下单未成功」，不误报已登记：

  ```text
  [f2 下单失败兜底] 下单未成功：RuntimeError: 订单库连接断开，请稍后重试或联系人工。
  ```
- **reducer 默认覆盖合并**：`history / turns` 这些持久化字段不能每轮传空值进去，否则会把快照覆盖掉；每轮只传本轮新增的 `user_input`，节点从快照恢复旧值再累积。
- 会话按 `thread_id` 由 `MemorySaver` 持久化。分类、闲聊、工具执行器全部可注入，离线自测 13 例，不读密钥不发真实 HTTP。

自测尾行：

```text
=== 客服工作流自测通过：LLM 分类(可降级) + MCP 查单 + 本地推荐 + 闲聊 + 持久化 + HITL 人工确认 + 空输入/工具异常兜底 ===
```

## 七、从单 Agent 到多智能体：三件套

### 1. `crew_min_crew.py`：Agent / Task / Crew 最小骨架

对齐 CrewAI 的四个抽象，用 dataclass 手写：

```python
@dataclass
class Agent:
    role: str          # 角色定位，如「研究员」「撰稿人」
    goal: str          # 写进系统提示
    backstory: str = ""
    llm: Optional[LlmFn] = None   # None 时懒加载默认 chat_completion

@dataclass
class Task:
    description: str
    agent: Agent
    expected_output: str = ""
    output: str = ""   # 执行后回填

@dataclass
class Crew:
    agents: list[Agent]
    tasks: list[Task]
    process: str = "sequential"   # 当前只支持 sequential；hierarchical 未做
```

`kickoff()` 按任务顺序执行，上游产出作为下游上下文（`_build_messages` 拼进 user 消息）；某个 Agent 的 LLM 抛异常时，该任务回可读错误话术，不打断整条链。真实输出：

```text
=== CrewAI 风格最小编组自测通过：sequential 顺序协作 + 上下文传递 + 异常兜底 + 校验 ===
原始输入: 多智能体协作骨架
执行链路: 研究员 -> 撰稿人
[研究员] 事实要点：该方案成本低、可离线自测、依赖可控。
[撰稿人] 成稿：结合研究结论，建议先以轻量骨架跑通协作，再按需引入重框架。
```

### 2. `crew_review_rework.py`：评审 + 返工回路

生产链之后加一个 Reviewer，协议是文本前缀（不强制 JSON，离线好断言）：

- 回复以 `APPROVED` 开头：通过，后接点评；
- 以 `REWORK` 开头：打回，后接修改意见；把「上一版成稿 + 评审意见」打回末位生产任务重写，再评审；
- 返工达到 `max_reworks`（默认 1）仍未通过：交付最后一版，并在结果里标注未通过，不无限循环；
- 格式无法识别：兜底放行，并在备注里写明「按通过处理」，避免评审格式问题触发死循环。

```text
=== 评审返工回路自测通过：一次通过 / 返工后通过 / 达上限交付 / 评审异常兜底 / 校验 ===
原始输入: 多智能体评审回路
执行链路: 研究员 -> 撰稿人 -> 评审
评审结论: 通过；返工 0 次
  第1轮评审: 通过 — 要点齐全，结论明确。
```

放到销售场景，这一层就是「主管审核话术」：比如发现「夸大承诺 / 漏说退换条件」就打回。**但要说清楚：仓库里 `ReviewCrew` 的评审 prompt 与示例是撰稿场景的通用形态，没有写销售话术审核规则。**

### 3. `crew_agent_tooluse.py`：工具白名单 + 记忆

给角色补「能动手、有记性」，对齐 `Agent(tools=[...])` 与自带 memory：

- `ToolAgent(tools=[...], memory=AgentMemory(), max_steps=4)`：**角色只允许用自己清单里的工具**，执行路由到 `tools.execute_tool`；
- ReAct 解析沿用 `min_agent.parse_react_step`，越权调用直接拦截并记入 blocked；
- 开工前从长期记忆召回相关事实写进系统提示，收工后写短期对话。

真实自测输出：

```text
=== Agent 接工具/记忆自测通过：授权工具 + 越权拒绝 + 异常兜底 + 记忆注入 ===
[1] calculator -> 5888
[2] 工具链 ['get_current_time', 'calculator']
[3] 越权拦截 calculator；实际执行 ['get_current_time']
[4] 异常兜底 -> 计算失败：不支持的表达式节点: Call...
[5] 短期记忆 4 条；长期召回已进系统提示
[6] 未知工具 / max_steps 均被拦截
```

## 八、给销售 / 售后接上知识库：RAG

客户问「USB 扩展坞掉盘怎么办」「电子专票什么时候能申请」，静态产品目录答不了，第 6 周做了 `rag_retriever.py`（1045 行）：

```text
data/knowledge/*.md|.pdf → 分节切块 → 向量化 → VectorStore 召回 top_k=6
   → 重排 top_n=3（0.6·余弦 + 0.4·查询词覆盖度）→ 阈值 min_score=0.15
   → 拼 context（≤600 字符，带 [1][2][3] 编号）→ LLM 带引用回答
```

- **切块**：2026-12-19 改成按 Markdown 标题硬切小节（`CHUNKER_VERSION = 'section-v2'`），块不跨小节；此前整篇 180 字符硬切会出现「块首挂耳机支架标题、正文是内胆包选购」的错配。
- **向量化**：无 numpy / chromadb，离线用带符号哈希到 256 维（英文数字词 + 中文单字 + 中文双字）；`DashScopeEmbedder` 同接口，1024 维，**单次请求最多 10 条**，所以 `max_batch=10` 分批。
- **阈值放调用方**：`VectorStore.search` 永远返回 top_k，「够不够格回答」是业务判断，由 `langgraph_rag_service.py` 的 `retrieve_node` 过滤；`RagDeps(min_score=0.15)` 可改。
- **未命中不调 LLM**：`route_retrieve` 判空走 `no_hit_node`，固定话术，LLM 调用 0 次。
- **增量与重试**：按文档 sha256 指纹增量入库（`incremental=True`）；429 / 5xx / 超时按指数退避重试，400 类永久错误不重试；检索失败降级成可读话术。
- **PDF**：`scripts/make_pdf_corpus.py` 用 chromium 把 Markdown 打印成真实中文 PDF；字体优先 `AR PL UMing CN`，载入时再把康熙部首（支→`⽀`、手→`⼿`）定向归一回汉字。PDF 是生成物，不入库。

`graphrag_min_demo.py` 是「产品 -belongs_to-> 类别 -has_policy-> 政策」规则建图的对照实验，只当 demo，没有替换线上链路。自测尾行：

```text
=== RAG 自测通过：切分 + 建库 + 召回 + 重排 + 拼接 + 端到端问答 + 空召回兜底 + 增量入库 + 失败重试退避 ===
=== RAG+LangGraph 融合自测通过：检索作为独立节点 + 阈值过滤 + 未命中/检索异常/生成异常兜底 + 订单分流 + 多轮持久化 ===
```

## 九、踩过的坑（汇总）

| 现象 | 原因 | 处理 |
|---|---|---|
| 22 块一次请求 embedding 报 HTTP 400 | DashScope 兼容模式单次上限 10 条 | 分批 `max_batch=10` |
| 跨轮断言「LLM 调用 0 次」失败 | LangGraph reducer 默认覆盖合并，计数累积不清零 | `normalize_node` 里显式清零 `steps / llm_calls` |
| 下单意图到了确认节点没等人就往下走 | `interrupt()` 首次返回的是 `__interrupt__` 暂停信号，不是决策 | 外部 `Command(resume=...)` 恢复；非批准一律按拒绝 |
| 某角色调了不该用的工具 | 工具注册表是全局的 | `ToolAgent.tools` 白名单 + 越权记 blocked |
| 评审回复格式跑偏导致反复打回 | 文本协议没有强约束 | 无法识别时兜底放行并备注，另设 `max_reworks` 上限 |
| PDF 里搜「支持」搜不到 | 字体把汉字写成康熙部首码位 | 生成侧换字体 + 载入侧定向归一化 |
| 未命中问题仍花一次 LLM 调用 | 检索和生成写在一个函数里 | 检索独立成节点，条件边判空走 `no_hit_node` |

## 十、边界（如实说明）

- **不是销售系统成品**：没有线索池、客户画像、跟进记录、外呼、报价单、CRM 集成；已有的是通用组件 + 本文的销售场景映射。多智能体三件套的示例角色是「研究员 → 撰稿人 → 评审」。
- **Cursor 未实际使用**：本机没装 Cursor，文中提示词没有在 Cursor 里逐条验证过；「用 Cursor 开发」给的是操作路线。
- **没有用官方 `crewai` 框架**：依赖较重且会升级既有 `mcp` / `httpx`，用自研 dataclass 骨架等价实现 sequential 编组与评审回路；`hierarchical`（主管分派）没做，`Crew` 的 `process` 只认 `sequential`。
- **没有 A2A 委派**：W7 原计划的「销售 Agent → 售后 Agent 通过 A2A 完成任务委派」属于欠账，未做。
- **下单是占位**：`create_order` 只生成占位订单号，未接库存 / 支付；产品推荐是本地静态目录。
- **真实 LLM 端到端未持续验证**：自测全部注入假 LLM / 假工具 / 离线哈希向量；2026-12-22 在云主机起服务后 `GET /health` 正常，但 `POST /chat` 走真实密钥 60 秒内未返回，原因未排查。
- **部署没实跑**：`docker compose` 文件已写，两个环境都没有 Docker 引擎，未实际构建运行；没有前端页面，没有 Demo 录屏 / GIF。
- **三篇发布稿都是仓库内草稿，未发布到平台**（需要本人账号操作）。

## 附：项目里的相关文件

- `src/chat_with_llm.py`（346 行）：LLM 调用层，`chat_completion` / `chat_json` / `chat_stream` / 重试与超时装饰器
- `src/tools.py`（195 行）、`src/min_agent.py`（411 行）、`src/memory.py`（347 行）：工具注册表、ReAct 循环、短期 / 长期记忆
- `src/mcp_order_server.py`（226 行）、`src/mcp_client.py`（111 行）、`src/mcp_db_tool.py`（222 行）：SQLite 订单库的 MCP 封装
- `src/langgraph_customer_service.py`（752 行）：单 Agent 客服工作流（意图路由 + 工具 + HITL + 兜底）
- `src/crew_min_crew.py`（275 行）、`src/crew_review_rework.py`（418 行）、`src/crew_agent_tooluse.py`（420 行）：多智能体三件套
- `src/rag_retriever.py`（1045 行）、`src/langgraph_rag_service.py`（752 行）、`src/graphrag_min_demo.py`（968 行）：RAG 底座、图工作流、GraphRAG 对照
- `tests/`：pytest 72 例，`python -m pytest tests -q`
- `notes/2026-11-09_cursor-modes-refactor.md`、`notes/2026-12-07`~`2026-12-13`：Cursor 三模式与多智能体 / RAG 逐日记录

---

*草稿备注（发布前删）：配图可放 ① LangGraph 客服状态流程图 ② Agent/Task/Crew 三件套关系示意 ③ RAG 五环节链路；标签建议：AI Agent、多智能体、Cursor、LangGraph、MCP、RAG、Python。发布前通读第十节，确认没有把设计映射写成已实现。*
