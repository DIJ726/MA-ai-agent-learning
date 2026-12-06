# MA-ai-agent-learning

八周 AI Agent 自学项目的练习与产物仓库：从 LLM 调用、ReAct 骨架、工具与记忆，到 MCP 自定义服务，再到 LangGraph 工作流编排，按周推进并以离线自测验证。

> 密钥只从本地 `.env` 读取，不写入代码、笔记或提交记录；`.env` 已被 `.gitignore` 排除，不入库。

## 阶段进度

| 周次 | 主题 | 主要产物 |
|---|---|---|
| W1–W2 | LLM 调用、JSON / SSE、Token 成本、对话历史 | `chat_with_llm.py`、`stream_chat.py`、`token_cost.py`、`memory.py` |
| W3 | ReAct 骨架、Function Calling、工具路由 | `min_agent.py`、`tools.py` |
| W4 | MCP Server / Client、订单数据库桥接、知识库资源 | `mcp_hello_server.py`、`mcp_order_server.py`、`mcp_knowledge_server.py`、`mcp_db_tool.py`、`mcp_client.py` |
| W5 | LangGraph 状态机工作流编排 | `langgraph_min_graph.py`、`langgraph_intent_routing.py`、`langgraph_customer_service.py` |
| W6 起 | CrewAI 多智能体 + RAG（未开始） | — |

## 目录结构

```
.
├── langgraph_customer_service.py   # W5 客服工作流主脚本（意图路由 + 工具 + HITL + 兜底）
├── langgraph_intent_routing.py     # W5 意图识别 → 条件路由骨架
├── langgraph_min_graph.py          # W5 官方最小图跑通
├── min_agent.py / tools.py / memory.py   # W3 ReAct 骨架、工具注册表、记忆
├── mcp_*_server.py / mcp_db_tool.py / mcp_client.py  # W4 MCP 服务与桥接
├── chat_with_llm.py                # LLM 调用层（chat_completion / chat_json，含重试与兜底）
├── notes/                          # 每日学习笔记
├── blog/                           # 阶段复盘博客草稿
├── docs/                           # MCP 调用链路文本存档
└── data/                           # 本地 SQLite 示例库（自动建表 + 种子，不入库）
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

## 运行方式

```bash
# 安装依赖
python -m pip install -r requirements.txt

# W5 客服工作流离线自测（分类 / 闲聊 LLM 注入假实现，不发起真实 HTTP）
python langgraph_customer_service.py
```

- 默认真实路径：分类 / 闲聊走 `chat_with_llm`，工具分派走 `tools.execute_tool`；需在 `.env` 配置 `DASHSCOPE_API_KEY`。
- 自测时通过 `ServiceDeps` 注入假分类器 / 假闲聊 / 假执行器，便于离线断言各分支与兜底。

## W5 检查点对照

- [x] `langgraph_customer_service.py`：含意图路由 + 工具调用 + 人工确认的客服工作流跑通（离线 13 例断言通过）。
- [x] 画出一张 LangGraph 状态流程图（见上方 Mermaid 图，随本 README 入库）。

## 已知边界与遗留

- 真实 LLM 端到端查库对话尚未在有网环境验证；当前工具链路以离线假实现断言。
- 产品推荐为本地静态目录，未接产品库 / 知识库；下单 `create_order` 为本地占位，未接库存 / 支付 / 订单创建。
- 工具异常只做文本兜底，未接自动重试、人工坐席降级或排队队列。
- 早期 MCP Inspector 截图仅存于本地，未随本仓库入库。
