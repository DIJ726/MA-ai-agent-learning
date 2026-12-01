# 学习笔记 · 周二 12/01 — 条件路由与意图分流骨架（第 5 周）

> 今天任务：理解状态机与条件路由 `conditional_edges`，搭一张「意图识别 → 分流」骨架图。产物 `langgraph_intent_routing.py`，离线自测通过，不调用真实 LLM。

---

## 一、状态机与条件路由

- **状态机**：工作流在不同状态（节点）之间跳转，走到哪个节点由当前 state 决定。周一的固定边是「写死顺序」，今天的条件边是「按 state 动态选下一个节点」。
- **条件边 `add_conditional_edges`**：从某个节点出发时，不指定唯一目标，而是交给一个**路由函数**——函数读当前 state，返回下一个要去的节点名，图据此分流。
- 路由函数返回的是节点名字符串；也可以传一张 `{返回值: 节点名}` 的映射表做别名。本项目直接返回节点名，意图到节点的映射集中在 `INTENT_TO_NODE` 常量里。

## 二、分流图链路

```
START
  └─ normalize          # 去空白、转小写
       └─ classify      # 规则识别 intent（order_query / product_recommend / chitchat）
            ├─ order_node      # 订单查询分支（占位）
            ├─ product_node    # 产品推荐分支（占位）
            └─ chat_node       # 闲聊 / 未识别分支（兜底）
                 └─ END（三个分支汇入同一结束节点）
```

- `intent` 字段是分流依据，由 `classify` 节点写回 state，条件边再读它路由。
- 三条分支处理完都连到 `END`，分支之间互不干扰。

## 三、关键写法（LangGraph 1.2）

```python
def classify_node(state) -> dict:
    intent = _classify(state["normalized"])   # 规则识别
    return {"intent": intent, "steps": state["steps"] + ["classify"]}

def route_by_intent(state) -> str:
    return INTENT_TO_NODE[state.get("intent", INTENT_CHITCHAT)]

builder.add_node("classify", classify_node)
builder.add_conditional_edges("classify", route_by_intent)  # 条件边
builder.add_edge("order_node", END)
builder.add_edge("product_node", END)
builder.add_edge("chat_node", END)
```

要点：
- 条件边挂在**分流源头节点**（`classify`）上，不是挂在目标分支上。
- 路由函数必须返回图中已注册的节点名；未命中默认落 `chitchat` 兜底，避免路由到不存在的节点。
- 分支节点只写自己负责的字段（`reply`、`steps`），其余字段保留。

## 四、意图识别的当前局限（后续替换）

- 今天用**关键词规则**离线分类：订单类（订单 / 单号 / 物流 / so-…）、产品类（推荐 / 价格 / 键盘…）、其余归闲聊。
- 规则覆盖不了同义改写、模糊表述和多意图；周四把 `classify` 节点换成 LLM 判定，处理节点再接既有 MCP 查单 / 推荐工具。
- 代码已把识别逻辑抽成纯函数 `_classify(normalized)`，替换成 LLM 时只动这一处，图结构和路由不用改。

## 五、自测结果（离线，未消耗 token）

| 输入 | 识别意图 | 末位节点 |
|---|---|---|
| 我想查一下订单 SO-20261101 | `order_query` | `order_node` |
| 推荐一款机械键盘 | `product_recommend` | `product_node` |
| 你好 | `chitchat` | `chat_node` |

- 断言：intent 与预期一致、链路末位节点正确、回复来自对应分支。运行 `python langgraph_intent_routing.py` 通过。

## 六、遗留与本周排期

- [ ] 周三：Checkpointer 持久化状态，落地 `langgraph_customer_service.py` 客服工作流。
- [ ] 周四：分类与处理节点接 LLM + 既有 MCP 工具，客服能查订单 / 推荐产品。
- [ ] 周五：Human-in-the-loop，加「下单前需人工确认」节点。

## 七、面试话术（可直接背）

> 条件路由用 `add_conditional_edges`：在分流节点上挂一个路由函数，函数读 state 返回下一个节点名，图据此动态跳转。本项目先做规则意图识别，把输入分成查单、推荐、闲聊三类，三条分支各自处理后汇入 END。规则分类只是骨架，后续把分类函数换成 LLM、分支节点接上 MCP 工具即可，图结构和路由映射不用动。

## 环境说明

- 依赖沿用昨日 `requirements.txt` 中的 `langgraph>=1.2`；云主机验证环境 Python 3.12.11 / langgraph 1.2.24。
