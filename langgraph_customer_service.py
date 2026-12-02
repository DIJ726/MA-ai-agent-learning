"""langgraph_customer_service.py — LangGraph 客服工作流主脚本（第 5 周周三产物）。

本周主线：用 LangGraph 把「意图识别 → 分流处理 → 回复」编排成可持久化的状态工作流。
在周一最小图、周二条件路由骨架之上，今天补齐两块：

1. **Checkpointer 状态持久化**：编译图时传入 ``MemorySaver``，按 ``thread_id`` 区分会话；
   同一线程多轮对话的 ``history``（问答历史）与 ``turns``（轮次）跨 ``invoke`` 保留，
   不同线程之间状态隔离。
2. **客服工作流骨架**：``normalize → classify → (订单 / 产品 / 闲聊) → finalize``，
   分支节点先出占位回复；周四再把分类与处理节点接 LLM + 既有 MCP 查单 / 推荐工具。

Checkpointer 使用要点（探针实测，LangGraph 1.2 默认 reducer）：
  - list / 数值字段默认是**覆盖合并**，不是追加；每次 ``invoke`` 显式传入的字段会盖掉快照值。
  - 因此每轮只传本轮新增的 ``user_input``；``history / turns`` 等持久化字段不在输入里给空值，
    由节点从快照恢复旧值后再累积，避免被空列表 / 0 覆盖。
  - 会话身份通过 ``config={"configurable": {"thread_id": ...}}`` 指定；``graph.get_state(config)``
    可读回某线程的当前快照。

离线自测：不读取 .env、不调用真实 LLM、不连数据库，覆盖「同线程两轮累积 / 跨线程隔离 / 快照读回」。

演进记录：
  - 周一：StateGraph 线性最小图（langgraph_min_graph.py）。
  - 周二：conditional_edges 条件路由三分支骨架（langgraph_intent_routing.py）。
  - 周三：Checkpointer 持久化会话状态，落地客服工作流主脚本 langgraph_customer_service.py。

后续任务分工（本周排期，不在今天实现）：
  - 周四：分类与分支节点接 LLM + MCP 工具（查订单 / 推荐产品）。
  - 周五：Human-in-the-loop，下单前人工确认中断节点。
"""

from __future__ import annotations

from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

# ---------------------------------------------------------------------------
# 意图常量与关键词规则（与周二骨架一致；规则未命中归闲聊，周四替换为 LLM 判定）
# ---------------------------------------------------------------------------
INTENT_ORDER = "order_query"
INTENT_PRODUCT = "product_recommend"
INTENT_CHITCHAT = "chitchat"

_ORDER_KEYWORDS = ("订单", "单号", "物流", "快递", "so-", "查询", "查一下")
_PRODUCT_KEYWORDS = ("推荐", "产品", "商品", "价格", "报价", "键盘", "哪款", "介绍")

INTENT_TO_NODE = {
    INTENT_ORDER: "order_node",
    INTENT_PRODUCT: "product_node",
    INTENT_CHITCHAT: "chat_node",
}


# ---------------------------------------------------------------------------
# State：跨节点、跨轮次共享的状态结构
# ---------------------------------------------------------------------------
class CustomerState(TypedDict):
    """客服工作流状态。

    字段说明：
        user_input: 本轮用户原始输入（每轮 invoke 唯一显式传入的字段）。
        normalized: 规范化后的输入（去首尾空白、转小写）。
        intent: 意图识别结果（order_query / product_recommend / chitchat）。
        reply: 本轮分支生成的回复。
        last_node: 本轮走到的处理分支节点名。
        history: 跨轮累积的问答历史，元素为 ``{"role": ..., "content": ...}``。
        turns: 已完成的轮次计数。
        steps: 本轮节点链路（仅本轮，不跨轮累积）。
    """

    user_input: str
    normalized: str
    intent: str
    reply: str
    last_node: str
    history: list[dict[str, str]]
    turns: int
    steps: list[str]


# ---------------------------------------------------------------------------
# Node：纯函数，读 state，返回要合并进 state 的字段更新
# ---------------------------------------------------------------------------
def normalize_node(state: CustomerState) -> dict[str, Any]:
    """规范化输入：去首尾空白、转小写。"""
    raw = state.get("user_input", "")
    return {"normalized": raw.strip().lower()}


def _classify(normalized: str) -> str:
    """离线关键词规则识别意图；先命中先归类，未命中归闲聊。"""
    text = normalized
    if any(kw in text for kw in _ORDER_KEYWORDS):
        return INTENT_ORDER
    if any(kw in text for kw in _PRODUCT_KEYWORDS):
        return INTENT_PRODUCT
    return INTENT_CHITCHAT


def classify_node(state: CustomerState) -> dict[str, Any]:
    """意图分类节点：把识别出的 intent 写回 state。"""
    return {"intent": _classify(state.get("normalized", ""))}


def _order_reply() -> str:
    """订单查询分支（占位；周四接 MCP 查单工具 get_order / list_orders）。"""
    return "【订单分支】将调用查单工具核对你的订单信息（占位回复，尚未接工具）。"


def _product_reply() -> str:
    """产品推荐分支（占位；周四接推荐工具）。"""
    return "【产品分支】将根据需求推荐对应产品（占位回复，尚未接工具）。"


def _chat_reply() -> str:
    """闲聊 / 未识别分支兜底应答。"""
    return "【闲聊分支】我可以帮你查订单或推荐产品，换个说法再试试。"


def handle_order_node(state: CustomerState) -> dict[str, Any]:
    """订单分支：生成本轮回复并记录分支节点。"""
    return {"reply": _order_reply(), "last_node": "order_node"}


def handle_product_node(state: CustomerState) -> dict[str, Any]:
    """产品分支：生成本轮回复并记录分支节点。"""
    return {"reply": _product_reply(), "last_node": "product_node"}


def handle_chitchat_node(state: CustomerState) -> dict[str, Any]:
    """闲聊分支：生成本轮回复并记录分支节点。"""
    return {"reply": _chat_reply(), "last_node": "chat_node"}


def finalize_node(state: CustomerState) -> dict[str, Any]:
    """收尾节点：把本轮问答追加进历史，轮次 +1，汇总本轮链路。

    history / turns 从快照恢复旧值后再累积（不在输入里传空值覆盖）。
    """
    history = state.get("history", []) + [
        {"role": "user", "content": state.get("user_input", "")},
        {"role": "assistant", "content": state.get("reply", "")},
    ]
    steps = ["normalize", "classify", state.get("last_node", ""), "finalize"]
    return {
        "history": history,
        "turns": state.get("turns", 0) + 1,
        "steps": [s for s in steps if s],
    }


# ---------------------------------------------------------------------------
# 条件路由：读 state["intent"] 返回目标节点名
# ---------------------------------------------------------------------------
def route_by_intent(state: CustomerState) -> str:
    """条件边路由函数：按意图返回对应处理节点名；未知意图兜底闲聊。"""
    return INTENT_TO_NODE.get(state.get("intent", ""), "chat_node")


# ---------------------------------------------------------------------------
# 图组装：节点注册 + 固定边 + 条件边 + Checkpointer 编译
# ---------------------------------------------------------------------------
def build_graph(checkpointer: Any | None = None):
    """组装并编译客服工作流图。

    Args:
        checkpointer: 状态持久化器；传入 ``MemorySaver`` 即开启按 thread_id 的会话持久化。
    """
    builder = StateGraph(CustomerState)

    builder.add_node("normalize", normalize_node)
    builder.add_node("classify", classify_node)
    builder.add_node("order_node", handle_order_node)
    builder.add_node("product_node", handle_product_node)
    builder.add_node("chat_node", handle_chitchat_node)
    builder.add_node("finalize", finalize_node)

    builder.add_edge(START, "normalize")
    builder.add_edge("normalize", "classify")
    builder.add_conditional_edges("classify", route_by_intent)

    builder.add_edge("order_node", "finalize")
    builder.add_edge("product_node", "finalize")
    builder.add_edge("chat_node", "finalize")
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)


class CustomerServiceAgent:
    """客服工作流门面：持有同一个 checkpointer，按 thread_id 维持多轮会话。

    用法::

        agent = CustomerServiceAgent()
        agent.chat("我想查一下订单 SO-20261101", thread_id="u1")
        agent.chat("推荐一款机械键盘", thread_id="u1")  # 同线程，历史保留
    """

    def __init__(self) -> None:
        self._checkpointer = MemorySaver()
        self._graph = build_graph(checkpointer=self._checkpointer)

    def chat(self, user_input: str, thread_id: str = "default") -> dict[str, Any]:
        """跑一轮工作流；同 thread_id 沿用快照状态，返回最终 state。"""
        config = {"configurable": {"thread_id": thread_id}}
        # 只传本轮输入；history / turns 等由节点从快照恢复后累积
        return self._graph.invoke({"user_input": user_input}, config=config)

    def snapshot(self, thread_id: str = "default") -> dict[str, Any]:
        """读回某线程当前快照值；无快照时返回空字典。"""
        config = {"configurable": {"thread_id": thread_id}}
        state = self._graph.get_state(config)
        return dict(state.values) if state and state.values else {}


# ---------------------------------------------------------------------------
# 离线自测：同线程累积 / 跨线程隔离 / 快照读回
# ---------------------------------------------------------------------------
def _self_check() -> None:
    agent = CustomerServiceAgent()

    # 1. 同线程两轮：历史与轮次跨轮累积
    first = agent.chat("我想查一下订单 SO-20261101", thread_id="t1")
    assert first["intent"] == INTENT_ORDER, first["intent"]
    assert first["last_node"] == "order_node", first["last_node"]
    assert first["turns"] == 1, first["turns"]
    assert len(first["history"]) == 2, first["history"]
    print("[t1 第 1 轮]", f"意图={first['intent']} 链路={' -> '.join(first['steps'])}")
    print("  回复:", first["reply"])

    second = agent.chat("推荐一款机械键盘", thread_id="t1")
    assert second["intent"] == INTENT_PRODUCT, second["intent"]
    assert second["last_node"] == "product_node", second["last_node"]
    assert second["turns"] == 2, second["turns"]
    assert len(second["history"]) == 4, second["history"]
    # 第一轮问答仍保留在历史开头
    assert second["history"][0] == {"role": "user", "content": "我想查一下订单 SO-20261101"}
    assert second["history"][-1]["role"] == "assistant"
    print("[t1 第 2 轮]", f"意图={second['intent']} 链路={' -> '.join(second['steps'])}")
    print("  回复:", second["reply"])
    print("  累积历史:", [(m["role"], m["content"]) for m in second["history"]])

    # 2. 跨线程隔离：新线程不继承 t1 的历史与轮次
    fresh = agent.chat("你好", thread_id="t2")
    assert fresh["intent"] == INTENT_CHITCHAT, fresh["intent"]
    assert fresh["turns"] == 1, fresh["turns"]
    assert len(fresh["history"]) == 2, fresh["history"]
    print("[t2 新线程]", f"意图={fresh['intent']} 轮次={fresh['turns']}（与 t1 隔离）")

    # 3. 快照读回：t1 快照轮次 = 2，历史 4 条
    snap = agent.snapshot("t1")
    assert snap.get("turns") == 2, snap
    assert len(snap.get("history", [])) == 4, snap
    print("[快照 t1]", f"turns={snap['turns']} history={len(snap['history'])} 条")

    print("\n=== Checkpointer 持久化客服工作流自测通过：同线程累积 / 跨线程隔离 / 快照可读 ===")


if __name__ == "__main__":
    try:
        _self_check()
    except AssertionError as exc:
        print(f"[自测失败] {exc}")
        raise
    except Exception as exc:  # 兜底：编译或调用异常给出可读提示，不裸奔堆栈
        print(f"[运行异常] {type(exc).__name__}: {exc}")
        raise
