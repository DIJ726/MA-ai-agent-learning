# 学习笔记 · 周一 11/30 — LangGraph State / Node / Edge 最小图（第 5 周）

> 今天任务：学 LangGraph 官方 tutorials 的 State / Node / Edge 三个基础概念，并跑通一张官方形态的最小图。产物 `langgraph_min_graph.py`，离线自测通过，不调用真实 LLM。

---

## 一、三个核心概念

- **State（状态）**：跨节点共享的数据结构。所有节点读同一份 state、把自己产出的字段合并回去，而不是在函数间层层传参。本项目用 `TypedDict` 定义字段与类型。
- **Node（节点）**：一个普通函数，输入当前 state，返回「需要合并进 state 的字段更新」。节点之间不互相直接调用，只通过 state 交换数据。
- **Edge（边）**：节点间的路由规则。今天用固定边 `add_edge` 决定执行顺序；按条件分流的 `conditional_edges` 留给周二。

## 二、最小图链路

```
START
  └─ normalize      # 去空白、转小写，写回 normalized / steps
       └─ echo_reply  # 基于 normalized 生成占位回复，写回 reply / steps
            └─ END
```

- `steps` 字段记录已执行节点名的顺序，用来观察链路是否按约定走通。
- 节点返回的是**字段更新字典**，框架负责把它合并进 state；不是返回整个 state。

## 三、关键写法（LangGraph 1.2）

```python
from typing import TypedDict
from langgraph.graph import StateGraph, START, END

class CustomerState(TypedDict):
    user_input: str
    normalized: str
    reply: str
    steps: list[str]

def normalize_node(state: CustomerState) -> dict:
    return {"normalized": state["user_input"].strip().lower(),
            "steps": state.get("steps", []) + ["normalize"]}

def echo_reply_node(state: CustomerState) -> dict:
    return {"reply": f"已收到：「{state['normalized']}",
            "steps": state.get("steps", []) + ["echo_reply"]}

builder = StateGraph(CustomerState)
builder.add_node("normalize", normalize_node)
builder.add_node("echo_reply", echo_reply_node)
builder.add_edge(START, "normalize")
builder.add_edge("normalize", "echo_reply")
builder.add_edge("echo_reply", END)

graph = builder.compile()
final_state = graph.invoke({"user_input": "...", "normalized": "", "reply": "", "steps": []})
```

要点：
- `START` 是入口虚拟节点，`END` 是结束虚拟节点；用 `add_edge` 串起入口、节点与结束。
- `compile()` 之后才能 `invoke()`；传入初始 state，返回执行完的最终 state。
- 节点函数返回部分字段即可，未返回的字段保留原值。

## 四、和第 3 周手搓 ReAct 的对照

- 第 3 周 `min_agent.py`：自己写 while 循环、解析 Thought/Action、手动分派工具、回填 Observation，状态靠类属性和记忆字典维护。
- 第 5 周 LangGraph：循环、状态合并、节点跳转由框架负责；我们只声明「状态是什么、有哪些节点、边怎么连」。后续条件分支、断点续跑（Checkpointer）也都由图结构承载。

## 五、自测结果（离线，未消耗 token）

- 输入 `  我想查一下订单 `，经 `normalize` 得到 `我想查一下订单`，再经 `echo_reply` 生成回复。
- 断言：`steps == ["normalize", "echo_reply"]`；`normalized` 与去空白小写结果一致；回复包含规范化输入。
- 运行 `python langgraph_min_graph.py` 通过，链路 `normalize -> echo_reply -> END`。

## 六、遗留与本周排期

- [ ] 周二：`conditional_edges` 条件路由，搭「意图识别 → 分流」骨架。
- [ ] 周三：Checkpointer 持久化状态，落地 `langgraph_customer_service.py` 客服工作流。
- [ ] 周四：节点里接 LLM 与既有 MCP 工具，客服能查订单 / 推荐产品。
- [ ] 周五：Human-in-the-loop，加「下单前需人工确认」节点。

## 七、面试话术（可直接背）

> LangGraph 把 Agent 抽象成一张图：State 是跨节点共享的 TypedDict，Node 是读 state、返回字段更新的纯函数，Edge 决定节点之间怎么跳转。先用 StateGraph 注册节点和固定边，compile 后 invoke 跑图，框架负责状态合并和执行顺序。和自己手写 while 循环相比，条件分支、断点续跑都能直接由图结构表达，后续客服工作流就是在这张图上接 LLM 和工具。

## 环境说明

- 本周新增依赖：`langgraph>=1.2`（已写入 `requirements.txt`）。
- 云主机验证环境：Python 3.12.11，安装 `langgraph 1.2.24`（连带 `langchain-core 1.8.5`）；本地 Windows 仓库按 `requirements.txt` 在既有 venv 安装即可。
