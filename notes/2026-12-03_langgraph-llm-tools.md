# W5 周四：节点接 LLM + 工具，客服能查订单 / 推荐产品

> 日期：2026-12-03（周四）｜阶段：第 5 周 LangGraph 工作流编排
> 产物：`langgraph_customer_service.py`（离线自测通过；分类 / 闲聊 LLM 注入假实现，未发起真实 HTTP、未读密钥）

## 一、今天解决什么

周三的客服骨架分支回复还是占位文本、意图靠关键词规则。今天把三类节点真正接上能力：

- **分类节点接 LLM**：用结构化 JSON 让模型判意图，模型不可用 / 解析失败时降级回关键词规则；
- **订单分支接 MCP 工具**：抽到订单号走 `get_order`，抽不到走 `list_orders` 列近期订单；
- **产品分支接推荐工具**：本地外设目录按关键词匹配，注册进既有工具注册表；
- **闲聊分支接 LLM**：模型应答，异常兜固定话术，不裸奔堆栈。

复用第 3 / 4 周既有层：`chat_with_llm`（chat_completion / chat_json）、`tools`（`TOOL_REGISTRY` / `Tool` / `execute_tool`）、`mcp_db_tool`（订单 MCP 桥接）、`mcp_order_server`（SQLite 订单库）。

## 二、核心做法

### 1. 依赖注入：默认真实实现，测试可替换

对齐 `min_agent.ReActAgent(llm=...)` 的注入约定，把外部依赖收进一个 dataclass：

```python
@dataclass
class ServiceDeps:
    classify_llm: Callable[[list[dict]], Optional[dict]]  # -> dict|None
    chat_llm: Callable[[list[dict]], str]
    tool_executor: Callable[[str, dict[str, Any]], str]
```

- 默认值分别是 `_default_classify`（chat_json）、`_default_chat`（chat_completion）、`execute_tool`；
- 自测时门面传入假分类器 / 假应答，**整条 LLM 链路不发起 HTTP**；
- 节点只通过闭包拿 deps，不直接读全局模型，便于离线验证与后续替换模型。

### 2. 分类节点：LLM 判定 + 关键词兜底

```python
data = deps.classify_llm(messages)          # chat_json 返回 {"intent": ..., "reason": ...}
if isinstance(data, dict) and data["intent"] in INTENT_TO_NODE:
    intent, source = candidate, "llm"
else:
    intent, source = _classify_keyword(normalized), "keyword"
```

- 系统提示把意图限定三选一：`order_query` / `product_recommend` / `chitchat`；
- 只有枚举内的结果才采信，模型乱输出一律降级；`classify_source` 标记本轮是 `llm` 还是 `keyword`，方便排查。

### 3. 订单节点：先抽单号，再选工具

```python
match = re.search(r"so-\d+", raw, re.IGNORECASE)
if match:
    observation = tool_executor("get_order", {"order_id": match.group(0).upper()})
else:
    observation = tool_executor("list_orders", {"limit": 5})
```

- 单号从**原始输入**抽取（`normalize` 已转小写，不能在规范化文本里认大写单号）；
- 工具观察文本回填到 `tool_observation`，`tool_calls` 记录本轮调用的工具名与入参摘要；
- 工具异常由 `execute_tool` / MCP 桥接兜成错误文本，不中断工作流。

### 4. 产品节点：本地推荐工具进注册表

`recommend_products` 按关键词匹配本地外设目录（键盘 / 鼠标 / 扩展坞 / 支架 / 包），未命中返回热门前三；按 `tools.Tool` 风格注册进 `TOOL_REGISTRY`，与订单 MCP 工具走同一个 `execute_tool` 分派入口。

### 5. 图结构（在周三骨架上替换节点实现）

```
START → normalize → classify ┬─ order_node   → finalize → END
                             ├─ product_node → finalize → END
                             └─ chat_node    → finalize → END
```

状态新增：`classify_source`、`tool_observation`、`tool_calls`；`history` / `turns` 的跨轮累积机制沿用周三结论。

## 三、离线自测结论（`python langgraph_customer_service.py`）

| # | 用例 | 断言 | 结果 |
|---|---|---|---|
| 1 | 查单 `SO-20261101` | 意图 `order_query`、来源 `llm`、`get_order` 观察含「张伟 / 329.00」 | 通过 |
| 2 | 无单号「看看最近订单」 | 意图 `order_query`，走 `list_orders` 列近期 5 单 | 通过 |
| 3 | 推荐「键盘」 | 意图 `product_recommend`，回复含键盘 K87 | 通过 |
| 4 | 新线程「你好」 | 意图 `chitchat`，假 LLM 应答，与 `t1` 隔离 | 通过 |
| 5 | 未知单号 `SO-00000000` | 返回「未找到」说明，不崩溃 | 通过 |
| 6 | 分类器返回 `None` | 降级关键词，`classify_source=keyword`，意图仍判对 | 通过 |
| 7 | 快照读回 `t1` | `turns=3`，历史 6 条 | 通过 |

## 四、边界与遗留

- **真实 LLM 端到端本轮未验证**：自测的分类 / 闲聊全部用假实现；默认真实路径（`chat_json` / `chat_completion`）代码已接通，但未在有网环境下跑真实模型对话。
- 产品推荐是**本地静态目录**，尚未接产品库 / 知识库；后续可换成 MCP 产品工具或 RAG 检索。
- 订单工具走本地 SQLite（MCP 内存直连），未连外部服务；`.env` 密钥只在 `chat_with_llm` 内读取，不写进脚本、笔记或提交记录。
- 周五排期：Human-in-the-loop，加「下单前人工确认」中断节点。

## 五、一句话复盘

节点接 LLM + 工具的关键是**把模型调用和工具分派都做成可替换依赖**：默认接真实实现，离线用假实现把编排、路由、兜底和持久化先验证掉；LLM 只负责分类 / 闲聊，取数一律走工具，模型不直接碰数据库。
