"""langgraph_intent_routing.py — 意图识别 + 条件路由骨架（第 5 周周二产物）。

在周一最小图（State / Node / Edge）基础上，今天引入**条件路由**：
- 先用规则把用户输入归类成一个意图（intent）；
- 再由 `add_conditional_edges` 根据 state 里的 intent，把图分流到不同处理节点；
- 三条分支各自处理后汇入 END。

今天的意图识别是**离线关键词规则**，不调用真实 LLM；周四再把分类节点替换成
LLM 判定，处理节点接既有 MCP 查单 / 推荐工具。

意图类别：
- `order_query`：查订单 / 单号 / 物流；
- `product_recommend`：问产品 / 推荐 / 价格；
- `chitchat`：其余闲聊或无法识别。

离线自测：不读取 .env、不消耗 token，覆盖三条分支各一例。

演进记录：
  - 周一：StateGraph 线性最小图（见 langgraph_min_graph.py）。
  - 周二：conditional_edges 条件路由，意图识别 → 三分支分流骨架。

后续任务分工（本周排期，不在今天实现）：
  - 周三：Checkpointer 持久化状态，落地 langgraph_customer_service.py。
  - 周四：分类与处理节点接 LLM + MCP 工具。
"""

from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph

# ---------------------------------------------------------------------------
# 意图常量与关键词规则（规则顺序即优先级，先命中先归类）
# ---------------------------------------------------------------------------
INTENT_ORDER = "order_query"
INTENT_PRODUCT = "product_recommend"
INTENT_CHITCHAT = "chitchat"

_ORDER_KEYWORDS = ("订单", "单号", "物流", "快递", "so-", "查询", "查一下")
_PRODUCT_KEYWORDS = ("推荐", "产品", "商品", "价格", "报价", "键盘", "哪款", "介绍")

# 意图 -> 处理节点名（条件边据此路由）
INTENT_TO_NODE = {
    INTENT_ORDER: "order_node",
    INTENT_PRODUCT: "product_node",
    INTENT_CHITCHAT: "chat_node",
}


# ---------------------------------------------------------------------------
# State：跨节点共享的状态结构
# ---------------------------------------------------------------------------
class CustomerState(TypedDict):
    """客服工作流共享状态。

    字段说明：
        user_input: 用户原始输入。
        normalized: 规范化后的输入（去首尾空白、转小写）。
        intent: 意图识别结果（order_query / product_recommend / chitchat）。
        reply: 分支节点生成的占位回复。
        steps: 已执行节点名的顺序记录，用于观察分流链路。
    """

    user_input: str
    normalized: str
    intent: str
    reply: str
    steps: list[str]


# ---------------------------------------------------------------------------
# Node：纯函数，读 state，返回要合并进 state 的字段更新
# ---------------------------------------------------------------------------
def normalize_node(state: CustomerState) -> dict:
    """规范化输入：去首尾空白、转小写，记录本节点已执行。"""
    raw = state.get("user_input", "")
    return {
        "normalized": raw.strip().lower(),
        "steps": state.get("steps", []) + ["normalize"],
    }


def _classify(normalized: str) -> str:
    """离线关键词规则识别意图；规则未命中归为闲聊。"""
    text = normalized
    if any(kw in text for kw in _ORDER_KEYWORDS):
        return INTENT_ORDER
    if any(kw in text for kw in _PRODUCT_KEYWORDS):
        return INTENT_PRODUCT
    return INTENT_CHITCHAT


def classify_node(state: CustomerState) -> dict:
    """意图分类节点：把识别出的 intent 写回 state。"""
    intent = _classify(state.get("normalized", ""))
    return {
        "intent": intent,
        "steps": state.get("steps", []) + ["classify"],
    }


def handle_order_node(state: CustomerState) -> dict:
    """订单查询分支（占位；周四接 MCP 查单工具）。"""
    reply = "【订单分支】将调用查单工具核对你的订单信息（占位回复，尚未接工具）。"
    return {"reply": reply, "steps": state.get("steps", []) + ["order_node"]}


def handle_product_node(state: CustomerState) -> dict:
    """产品推荐分支（占位；周四接推荐工具）。"""
    reply = "【产品分支】将根据需求推荐对应产品（占位回复，尚未接工具）。"
    return {"reply": reply, "steps": state.get("steps", []) + ["product_node"]}


def handle_chitchat_node(state: CustomerState) -> dict:
    """闲聊 / 未识别分支兜底应答。"""
    reply = "【闲聊分支】我可以帮你查订单或推荐产品，换个说法再试试。"
    return {"reply": reply, "steps": state.get("steps", []) + ["chat_node"]}


# ---------------------------------------------------------------------------
# 条件路由：读 state["intent"] 返回目标节点名
# ---------------------------------------------------------------------------
def route_by_intent(state: CustomerState) -> str:
    """条件边路由函数：按意图返回对应处理节点名。"""
    return INTENT_TO_NODE[state.get("intent", INTENT_CHITCHAT)]


# ---------------------------------------------------------------------------
# 图组装：节点注册 + 固定边 + 条件边 + 编译
# ---------------------------------------------------------------------------
def build_graph():
    """组装：START -> normalize -> classify -> (条件分流) -> 分支 -> END。"""
    builder = StateGraph(CustomerState)

    builder.add_node("normalize", normalize_node)
    builder.add_node("classify", classify_node)
    builder.add_node("order_node", handle_order_node)
    builder.add_node("product_node", handle_product_node)
    builder.add_node("chat_node", handle_chitchat_node)

    builder.add_edge(START, "normalize")
    builder.add_edge("normalize", "classify")
    builder.add_conditional_edges("classify", route_by_intent)

    builder.add_edge("order_node", END)
    builder.add_edge("product_node", END)
    builder.add_edge("chat_node", END)

    return builder.compile()


def run_demo(user_input: str) -> dict:
    """跑一遍分流图并返回最终 state。供自测与后续模块复用。"""
    graph = build_graph()
    return graph.invoke({
        "user_input": user_input,
        "normalized": "",
        "intent": "",
        "reply": "",
        "steps": [],
    })


def _self_check() -> None:
    """离线自测：三条分支各一例，断言意图、末位节点与分支回复正确。"""
    cases = [
        ("我想查一下订单 SO-20261101", INTENT_ORDER, "order_node"),
        ("推荐一款机械键盘", INTENT_PRODUCT, "product_node"),
        ("你好", INTENT_CHITCHAT, "chat_node"),
    ]

    for raw, expected_intent, expected_node in cases:
        final = run_demo(raw)
        assert final["intent"] == expected_intent, f"[{raw}] 意图不符：{final['intent']}"
        assert final["steps"][-1] == expected_node, f"[{raw}] 末位节点不符：{final['steps']}"
        assert expected_node in final["steps"], f"[{raw}] 未走预期分支：{final['steps']}"
        print(f"输入: {raw}")
        print(f"  意图: {final['intent']} | 链路: {' -> '.join(final['steps'])}")
        print(f"  回复: {final['reply']}")

    print("\n=== 条件路由骨架自测通过：三条分支分流正确 ===")


if __name__ == "__main__":
    try:
        _self_check()
    except AssertionError as exc:
        print(f"[自测失败] {exc}")
        raise
    except Exception as exc:  # 兜底：编译或调用异常给出可读提示，不裸奔堆栈
        print(f"[运行异常] {type(exc).__name__}: {exc}")
        raise
