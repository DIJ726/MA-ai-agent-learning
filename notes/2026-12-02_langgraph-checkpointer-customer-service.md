# W5 周三：Checkpointer 状态持久化 + 客服工作流主脚本

> 日期：2026-12-02（周三）｜阶段：第 5 周 LangGraph 工作流编排
> 产物：`langgraph_customer_service.py`（离线自测通过，未调用真实 LLM、未读 `.env`）

## 一、今天解决什么

周一跑通线性最小图、周二搭好条件路由三分支后，今天把骨架落成**可多轮对话的客服工作流**，并补上 LangGraph 的状态持久化能力：

- 用 **Checkpointer** 按会话（`thread_id`）保存状态，同一用户多轮对话之间历史、轮次不丢；
- 不同会话之间状态隔离；
- 收尾节点统一把本轮问答写进历史、轮次 +1；
- 分支回复仍是占位，周四再接 LLM 判定和 MCP 查单 / 推荐工具。

## 二、核心概念

### 1. Checkpointer（状态检查点）

编译图时传入一个 checkpointer：

```python
from langgraph.checkpoint.memory import MemorySaver

checkpointer = MemorySaver()
graph = builder.compile(checkpointer=checkpointer)
```

- **`MemorySaver`**：内存里存检查点，进程结束即失效，适合开发 / 离线自测。
- 生产可换 SQLite / Postgres 等持久化 checkpointer，把快照落到数据库，重启后仍能恢复会话。
- checkpointer 由**同一个图实例**持有；多轮对话必须复用同一个 checkpointer，否则历史无法跨 `invoke` 保留。

### 2. `thread_id`：会话身份

每次 `invoke` 通过 config 指定会话：

```python
config = {"configurable": {"thread_id": "u1"}}
graph.invoke({"user_input": "..."}, config=config)
```

- 同一 `thread_id`：读回上一轮快照，在其基础上继续更新。
- 不同 `thread_id`：各自独立，互不可见。
- `graph.get_state(config)` 可读回某线程当前快照值，用于调试 / 查看历史。

### 3. 图结构（今天的客服工作流）

```
START → normalize → classify ┬─ order_node   → finalize → END
                             ├─ product_node → finalize → END
                             └─ chat_node    → finalize → END
```

- `normalize`：输入规范化（去空白、转小写）。
- `classify`：规则识别意图（订单 / 产品 / 闲聊）。
- 三个分支节点：生成本轮占位回复、记录走到的分支。
- `finalize`：统一收尾——把本轮 user/assistant 问答追加进 `history`，`turns +1`，汇总本轮 `steps`。

## 三、关键坑点：默认 reducer 是「覆盖」不是「追加」

探针实测（LangGraph 1.2）：State 里的 `list` / 数值字段，默认合并方式是**用新值覆盖旧值**，不会自动追加。

错误做法：每轮都把 `history=[]`、`turns=0` 传进 `invoke`，输入字段会盖掉快照里的旧值，结果历史只剩本轮、轮次回到 1。

正确做法：

- 每轮**只传本轮新增的 `user_input`**；
- `history`、`turns` 等持久化字段不在输入里给空值，由节点从快照恢复旧值后再累积：

```python
def finalize_node(state):
    history = state.get("history", []) + [
        {"role": "user", "content": state.get("user_input", "")},
        {"role": "assistant", "content": state.get("reply", "")},
    ]
    return {"history": history, "turns": state.get("turns", 0) + 1}
```

> 若需要 list 自动追加合并，可给字段标注自定义 reducer（如 `Annotated[list, operator.add]`）；今天用「读旧值 + 追加后写回」的方式，行为更直观。

## 四、离线自测结论（`python langgraph_customer_service.py`）

| 用例 | 断言 | 结果 |
|---|---|---|
| `t1` 第 1 轮：查订单 | 意图 `order_query`，走 `order_node`，`turns=1`，历史 2 条 | 通过 |
| `t1` 第 2 轮：推荐产品 | 意图 `product_recommend`，走 `product_node`，`turns=2`，历史 4 条；第一轮问答仍在开头 | 通过 |
| `t2` 新线程：你好 | 意图 `chitchat`，`turns=1`，与 `t1` 隔离 | 通过 |
| 快照读回 `t1` | `turns=2`，历史 4 条 | 通过 |

## 五、边界与遗留

- 意图分类仍是**关键词规则**（纯函数 `_classify`），周四替换为 LLM 判定。
- 分支回复是**占位文本**；周四接既有 MCP 工具：`get_order` / `list_orders`（见 `mcp_db_tool.py`、`tools.py`）。
- 今天未接真实 LLM、未连数据库；`.env` 密钥不进入本脚本与提交记录。
- 周五排期：Human-in-the-loop，加「下单前人工确认」中断节点。

## 六、一句话复盘

Checkpointer 解决「多轮会话状态存哪、按谁隔离」；要让历史跨轮累积，记住**默认覆盖合并、每轮只传新输入**，持久化字段交给节点从快照恢复后再更新。
