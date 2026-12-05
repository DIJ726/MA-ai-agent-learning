# W5 周六：补全条件分支与异常回退

> 日期：2026-12-05（周六）｜阶段：第 5 周 LangGraph 工作流编排
> 产物：`langgraph_customer_service.py`（离线自测 13 例通过；分类 / 闲聊 LLM 注入假实现，未发起真实 HTTP、未读密钥）

## 一、今天解决什么

周四周五把「分类 → 分流 → 工具 / 人工确认」主链路跑通后，今天按排期补**条件分支覆盖**与**异常回退**两块短板：

- **空输入分支**：用户只发空白消息时，旧流程仍会进分类、再调闲聊 LLM；现在 normalize 后先判空，直接回友好提示，不消耗分类 / 闲聊调用，也不调任何工具。
- **工具调用异常兜底**：查单 / 推荐 / 下单三个工具节点原先默认执行器不会抛，但依赖可被注入；执行器一旦抛异常（如订单库断连），旧实现会把异常抛断整轮。统一抽 `_safe_invoke` 兜成可读错误话术。
- **失败不误报**：批准后的下单节点，工具异常时回「下单未成功」，绝不在失败时输出「订单已登记」。

> 说明：排期要求对照《LangGraph 开发 AI Agent 实践》对应章节；本轮运行环境无该书电子副本，章节逐条页码未核对，做法按 LangGraph 条件边（`conditional_edges`）与节点级异常兜底的通用模式落地。

## 二、核心做法

### 1. 空输入条件边

```python
def route_empty(state: CustomerState) -> str:
    return "empty_node" if not state.get("normalized", "").strip() else "classify"

builder.add_edge(START, "normalize")
builder.add_conditional_edges("normalize", route_empty)  # empty_node / classify
builder.add_edge("empty_node", "finalize")
```

- `normalize` 不再直连 `classify`，而是经 `route_empty` 二选一；
- `empty_node` 只回提示文本，`tool_calls` 为空，`route_note="empty_input"`；
- `finalize` 汇总链路时识别空输入分支，steps 里不伪造 `classify` 这一跳。

### 2. 工具调用统一兜底 `_safe_invoke`

```python
def _safe_invoke(tool_executor, name, arguments):
    record = {"tool": name, "arguments": json.dumps(arguments, ensure_ascii=False)}
    try:
        observation = tool_executor(name, arguments)
        return observation, record, None
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
        record["error"] = error
        return f"工具 {name} 暂时不可用：{error}，请稍后再试。", record, error
```

- 返回 `(observation, record, error)`：`error=None` 表示正常；异常时 observation 已是兜底话术，`record` 带 `error` 键便于回溯；
- 对齐既有 `tools.execute_tool` 与 MCP `_wrap_mcp_call` 的「异常转文本、不中断循环」风格；
- 查单 / 推荐 / 下单三个节点都走这同一个入口。

### 3. 下单失败与查单失败的话术区分

- 查单 / 推荐失败：回「工具暂时不可用 + 原因 + 稍后再试」；
- 下单失败：回「下单未成功：原因，请稍后重试或联系人工」，回复里**不含**「已登记 / 占位订单号」，避免把失败说成成功；
- `route_note="tool_error"` 标记本轮走了工具异常兜底，正常分支为空字符串。

### 4. 既有兜底保留（未改动）

- 分类 LLM 异常 / 返回非法枚举 → 降级关键词规则（`classify_source="keyword"`）；
- 闲聊 LLM 异常 → 固定话术；
- 未知意图路由 → 兜底闲聊节点（`route_by_intent` 的 `.get(..., "chat_node")`，属防御性分支）；
- 未知单号 → MCP 桥接返回「未找到」文本，不崩溃。

## 三、离线自测结论（`python langgraph_customer_service.py`）

既有 10 例（查单 / 列单 / 推荐 / 闲聊隔离 / 未知单号 / 分类降级 / 快照持久化 / 下单中断 / 批准 / 拒绝）回归通过；本轮新增 3 例：

| # | 用例 | 断言 | 结果 |
|---|---|---|---|
| 11 | 空输入 `"   "` | 走 `empty_node`，`tool_calls=[]`，`route_note=empty_input`，回复含「具体需求」 | 通过 |
| 12 | 注入抛 `RuntimeError` 的执行器查单 | 不崩溃，回复含「暂时不可用」，`route_note=tool_error`，tool_calls 条目带 `error` | 通过 |
| 13 | 批准后下单工具异常 | 走 `approved_node`，回复「下单未成功」，不含「已登记」 | 通过 |

`py_compile` 通过；本轮脚本与笔记无密钥字面量，`.env` 不入库。

## 四、边界与遗留

- **工具异常只做文本兜底**：没有接入自动重试、降级到人工坐席或排队队列；重试策略可复用 `chat_with_llm.retry` 的思路后续补。
- **真实 LLM 端到端仍未验证**：分类 / 闲聊走假实现；默认真实路径代码已接通，未在有网环境跑真实模型。
- **下单仍是本地占位**：`create_order` 只生成占位订单号，未接库存 / 支付 / 订单创建；异常兜底只覆盖工具调用层，未覆盖履约链路。
- 未知意图兜底闲聊是防御分支：当前分类器总会降级到四个合法意图之一，该分支正常输入下不会触发，保留以应对未来新增意图未登记的情况。
- 周日排期：整理本周产物 + 画 LangGraph 状态流程图，图入 README；对照 W5 检查点（含意图路由 + 工具调用 + 人工确认的客服工作流跑通、一张状态流程图）。

## 五、一句话复盘

条件分支要在**进重逻辑之前**先把非法 / 空输入挡掉；异常回退要落在**每个可能抛错的边界**（这里是工具调用层），并且按动作性质区分话术——查不到可以稍后再试，下单失败绝不能说成已成功。
