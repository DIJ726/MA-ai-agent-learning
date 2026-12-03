"""langgraph_customer_service.py — LangGraph 客服工作流主脚本（第 5 周产物）。

本周主线：用 LangGraph 把「意图识别 → 分流处理 → 回复」编排成可持久化的状态工作流。

演进记录：
  - 周一：StateGraph 线性最小图（langgraph_min_graph.py）。
  - 周二：conditional_edges 条件路由三分支骨架（langgraph_intent_routing.py）。
  - 周三：Checkpointer 持久化会话状态，落地客服工作流主脚本（占位回复）。
  - 周四：分类节点接 LLM 做意图判定（失败降级关键词规则）；订单分支接既有
    MCP 查单工具（get_order / list_orders），产品分支接本地推荐工具
    recommend_products；闲聊分支接 LLM 应答，异常兜固定话术。

周四链路：``normalize → classify(LLM 判定/关键词兜底) →
(订单 / 产品 / 闲聊) → finalize``。

依赖注入（对齐 min_agent.ReActAgent 的 llm 注入约定）：
  - ``classify_llm(messages) -> dict|None``：默认走 chat_with_llm.chat_json 拿结构化意图；
    测试时可注入假分类器，不发起真实 HTTP。
  - ``chat_llm(messages) -> str``：默认走 chat_with_llm.chat_completion；测试可注入假应答。
  - ``tool_executor(name, arguments) -> str``：默认走 tools.execute_tool 分派到注册表工具。

Checkpointer 使用要点（探针实测，LangGraph 1.2 默认 reducer）：
  - list / 数值字段默认是**覆盖合并**，不是追加；每次 ``invoke`` 显式传入的字段会盖掉快照值。
  - 因此每轮只传本轮新增的 ``user_input``；``history / turns`` 等持久化字段不在输入里给空值，
    由节点从快照恢复旧值后再累积，避免被空列表 / 0 覆盖。
  - 会话身份通过 ``config={"configurable": {"thread_id": ...}}`` 指定；``graph.get_state(config)``
    可读回某线程的当前快照。

离线自测：分类 / 闲聊 LLM 全部注入假实现，不读取密钥、不发起真实 HTTP；订单工具走本地
SQLite（MCP 内存直连），不连外部服务。真实 LLM 端到端链路本轮未在有网环境下验证。

后续任务分工（本周排期，不在今天实现）：
  - 周五：Human-in-the-loop，下单前人工确认中断节点。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

import chat_with_llm
from tools import TOOL_REGISTRY, Tool, execute_tool

# ---------------------------------------------------------------------------
# 意图常量与关键词兜底规则（LLM 不可用 / 解析失败时回退到这套规则）
# ---------------------------------------------------------------------------
INTENT_ORDER = "order_query"
INTENT_PRODUCT = "product_recommend"
INTENT_CHITCHAT = "chitchat"

_ORDER_KEYWORDS = ("订单", "单号", "物流", "快递", "so-", "查询", "查一下")
_PRODUCT_KEYWORDS = ("推荐", "产品", "商品", "价格", "报价", "键盘", "鼠标", "哪款", "介绍")

INTENT_TO_NODE = {
    INTENT_ORDER: "order_node",
    INTENT_PRODUCT: "product_node",
    INTENT_CHITCHAT: "chat_node",
}

_INTENT_SYSTEM_PROMPT = (
    "你是电商客服的意图分类器。只把用户消息归到以下三类之一：\n"
    f"- {INTENT_ORDER}：查询订单、单号、物流、快递、售后进度。\n"
    f"- {INTENT_PRODUCT}：咨询、推荐、比较商品 / 产品 / 价格。\n"
    f"- {INTENT_CHITCHAT}：寒暄、闲聊、与订单和商品无关的内容。\n"
    '只输出 JSON：{"intent": "三选一", "reason": "一句话理由"}。'
)

_CHAT_SYSTEM_PROMPT = (
    "你是友好的电商客服，回答简洁；主要协助查订单、推荐产品，不编造不存在的订单或商品。"
)

# 订单号形如 SO-20261101（大小写不敏感）
_ORDER_ID_PATTERN = re.compile(r"so-\d+", re.IGNORECASE)


# ---------------------------------------------------------------------------
# 本地产品目录 + 推荐工具（产品分支复用 tools.Tool 注册表风格）
# ---------------------------------------------------------------------------
_PRODUCT_CATALOG: list[dict[str, Any]] = [
    {"name": "机械键盘 K87", "price": 329.00, "tags": ["键盘", "机械键盘", "87键", "办公", "游戏"],
     "desc": "87 键紧凑布局，热插拔轴体，适合办公与游戏。"},
    {"name": "无线鼠标 M2", "price": 129.50, "tags": ["鼠标", "无线鼠标", "便携"],
     "desc": "2.4G 无线静音鼠标，轻量便携。"},
    {"name": "USB 扩展坞", "price": 219.90, "tags": ["扩展坞", "接口", "笔记本", "usb"],
     "desc": "多接口扩展坞，给笔记本补齐 USB / 视频接口。"},
    {"name": "显示器支架", "price": 189.00, "tags": ["支架", "显示器", "人体工学", "升降"],
     "desc": "显示器升降支架，节省桌面空间。"},
    {"name": "耳机支架", "price": 59.00, "tags": ["支架", "耳机", "收纳"],
     "desc": "头戴耳机立式收纳支架。"},
    {"name": "笔记本内胆包", "price": 79.90, "tags": ["包", "内胆包", "笔记本", "收纳", "保护"],
     "desc": "防震笔记本内胆包。"},
]


def recommend_products(arguments: dict[str, Any]) -> str:
    """按偏好关键词从本地外设目录推荐商品；未命中时返回热门款式。工具结果以文本回传。"""
    query = str(arguments.get("query", "")).strip().lower()
    matched: list[dict[str, Any]] = []
    if query:
        for item in _PRODUCT_CATALOG:
            if any(tag.lower() in query for tag in item["tags"]):
                matched.append(item)
    if not matched:
        matched = _PRODUCT_CATALOG[:3]  # 无明确偏好：给热门前三款

    lines = ["为你推荐以下外设："]
    for item in matched[:3]:
        lines.append(f"- {item['name']}（¥{item['price']:.2f}）：{item['desc']}")
    if not query:
        lines.append("（未指定偏好，以上为热门款式）")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 依赖默认实现：默认走既有 LLM 层；自测时由门面注入假实现
# ---------------------------------------------------------------------------
def _default_classify(messages: list[dict]) -> Optional[dict]:
    """默认意图分类：chat_json 拿结构化 JSON；解析失败返回 None（由节点降级关键词）。"""
    data, _raw = chat_with_llm.chat_json(messages)
    return data if isinstance(data, dict) else None


def _default_chat(messages: list[dict]) -> str:
    """默认闲聊应答：普通 chat completion。"""
    return chat_with_llm.chat_completion(messages)


@dataclass
class ServiceDeps:
    """节点运行所需的外部依赖，便于离线注入假实现。

    属性:
        classify_llm: 分类调用器，签名 ``(messages) -> dict|None``。
        chat_llm: 闲聊调用器，签名 ``(messages) -> str``。
        tool_executor: 工具分派器，签名 ``(tool_name, arguments) -> str``。
    """

    classify_llm: Callable[[list[dict]], Optional[dict]] = _default_classify
    chat_llm: Callable[[list[dict]], str] = _default_chat
    tool_executor: Callable[[str, dict[str, Any]], str] = execute_tool


# ---------------------------------------------------------------------------
# State：跨节点、跨轮次共享的状态结构
# ---------------------------------------------------------------------------
class CustomerState(TypedDict):
    """客服工作流状态。

    字段说明：
        user_input: 本轮用户原始输入（每轮 invoke 唯一显式传入的字段）。
        normalized: 规范化后的输入（去首尾空白、转小写）。
        intent: 意图识别结果（order_query / product_recommend / chitchat）。
        classify_source: 意图来源，``llm`` 或 ``keyword``（兜底）。
        reply: 本轮分支生成的回复。
        last_node: 本轮走到的处理分支节点名。
        tool_observation: 本轮工具返回的观察文本（闲聊为空）。
        tool_calls: 本轮调用的工具名与入参摘要（仅本轮，不跨轮累积）。
        history: 跨轮累积的问答历史，元素为 ``{"role": ..., "content": ...}``。
        turns: 已完成的轮次计数。
        steps: 本轮节点链路（仅本轮，不跨轮累积）。
    """

    user_input: str
    normalized: str
    intent: str
    classify_source: str
    reply: str
    last_node: str
    tool_observation: str
    tool_calls: list[dict[str, str]]
    history: list[dict[str, str]]
    turns: int
    steps: list[str]


# ---------------------------------------------------------------------------
# 工具注册：MCP 订单工具 + 本地推荐工具，进同一注册表
# ---------------------------------------------------------------------------
def _ensure_tools() -> None:
    """把订单 MCP 工具桥接进注册表，并补注册本地推荐工具；重复调用覆盖不叠加。"""
    from mcp_db_tool import register_mcp_order_tools
    import mcp_order_server

    mcp_order_server._init_db()  # 幂等：表为空才写种子订单
    register_mcp_order_tools()

    if "recommend_products" not in TOOL_REGISTRY:
        TOOL_REGISTRY["recommend_products"] = Tool(
            name="recommend_products",
            description="按用户偏好关键词从本地外设目录推荐商品；未命中时返回热门款式。",
            parameters={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "用户偏好关键词，如键盘 / 鼠标 / 扩展坞"}
                },
                "required": ["query"],
            },
            func=recommend_products,
        )


# ---------------------------------------------------------------------------
# Node：纯函数，读 state，返回要合并进 state 的字段更新（依赖经闭包注入）
# ---------------------------------------------------------------------------
def _classify_keyword(normalized: str) -> str:
    """离线关键词规则识别意图；先命中先归类，未命中归闲聊。"""
    text = normalized
    if any(kw in text for kw in _ORDER_KEYWORDS):
        return INTENT_ORDER
    if any(kw in text for kw in _PRODUCT_KEYWORDS):
        return INTENT_PRODUCT
    return INTENT_CHITCHAT


def _build_nodes(deps: ServiceDeps) -> dict[str, Callable[[CustomerState], dict[str, Any]]]:
    """根据依赖组装一套节点函数；节点只通过闭包拿 deps，不直接读全局 LLM。"""

    def normalize_node(state: CustomerState) -> dict[str, Any]:
        """规范化输入：去首尾空白、转小写。"""
        raw = state.get("user_input", "")
        return {"normalized": raw.strip().lower()}

    def classify_node(state: CustomerState) -> dict[str, Any]:
        """意图分类：先 LLM JSON 判定；失败 / 非法枚举降级关键词规则。"""
        user = state.get("user_input", "")
        messages = [
            {"role": "system", "content": _INTENT_SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ]
        intent: Optional[str] = None
        source = "keyword"
        try:
            data = deps.classify_llm(messages)
            if isinstance(data, dict):
                candidate = str(data.get("intent", "")).strip()
                if candidate in INTENT_TO_NODE:
                    intent = candidate
                    source = "llm"
        except Exception:  # noqa: BLE001 - LLM 异常不阻断流程，降级关键词
            intent = None
        if intent is None:
            intent = _classify_keyword(state.get("normalized", ""))
        return {"intent": intent, "classify_source": source}

    def order_node(state: CustomerState) -> dict[str, Any]:
        """订单分支：抽到单号查具体一单；否则列近期订单并提示补单号。"""
        raw = state.get("user_input", "")
        calls: list[dict[str, str]] = []
        match = _ORDER_ID_PATTERN.search(raw)
        if match:
            order_id = match.group(0).upper()
            observation = deps.tool_executor("get_order", {"order_id": order_id})
            calls.append({"tool": "get_order", "arguments": f'{{"order_id": "{order_id}"}}'})
            reply = observation
        else:
            observation = deps.tool_executor("list_orders", {"limit": 5})
            calls.append({"tool": "list_orders", "arguments": '{"limit": 5}'})
            reply = "你还没有提供订单号，以下是近期订单；告诉我单号我再帮你细查：\n" + observation
        return {
            "reply": reply,
            "last_node": "order_node",
            "tool_observation": observation,
            "tool_calls": calls,
        }

    def product_node(state: CustomerState) -> dict[str, Any]:
        """产品分支：按关键词调用本地推荐工具。"""
        query = state.get("normalized", "")
        observation = deps.tool_executor("recommend_products", {"query": query})
        return {
            "reply": observation,
            "last_node": "product_node",
            "tool_observation": observation,
            "tool_calls": [{"tool": "recommend_products", "arguments": f'{{"query": "{query}"}}'}],
        }

    def chat_node(state: CustomerState) -> dict[str, Any]:
        """闲聊分支：LLM 应答；调用异常兜固定话术，不裸奔堆栈。"""
        messages = [
            {"role": "system", "content": _CHAT_SYSTEM_PROMPT},
            {"role": "user", "content": state.get("user_input", "")},
        ]
        try:
            reply = deps.chat_llm(messages)
        except Exception:  # noqa: BLE001 - 模型不可用时给兜底应答
            reply = "【闲聊分支】我可以帮你查订单或推荐产品，换个说法再试试。"
        return {
            "reply": reply,
            "last_node": "chat_node",
            "tool_observation": "",
            "tool_calls": [],
        }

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

    return {
        "normalize": normalize_node,
        "classify": classify_node,
        "order_node": order_node,
        "product_node": product_node,
        "chat_node": chat_node,
        "finalize": finalize_node,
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
def build_graph(checkpointer: Any | None = None, deps: ServiceDeps | None = None):
    """组装并编译客服工作流图。

    Args:
        checkpointer: 状态持久化器；传入 ``MemorySaver`` 即开启按 thread_id 的会话持久化。
        deps: 外部依赖（分类 / 闲聊 LLM、工具分派器）；传 None 用默认真实实现。
    """
    deps = deps or ServiceDeps()
    nodes = _build_nodes(deps)
    builder = StateGraph(CustomerState)

    for name, func in nodes.items():
        builder.add_node(name, func)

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

    Args:
        classify_llm: 覆盖默认分类调用器（测试注入假分类器）。
        chat_llm: 覆盖默认闲聊调用器（测试注入假应答）。
        tool_executor: 覆盖默认工具分派器（一般不用改）。

    用法::

        agent = CustomerServiceAgent()
        agent.chat("我想查一下订单 SO-20261101", thread_id="u1")
        agent.chat("推荐一款机械键盘", thread_id="u1")  # 同线程，历史保留
    """

    def __init__(
        self,
        classify_llm: Optional[Callable[[list[dict]], Optional[dict]]] = None,
        chat_llm: Optional[Callable[[list[dict]], str]] = None,
        tool_executor: Optional[Callable[[str, dict[str, Any]], str]] = None,
    ) -> None:
        _ensure_tools()
        deps = ServiceDeps(
            classify_llm=classify_llm or _default_classify,
            chat_llm=chat_llm or _default_chat,
            tool_executor=tool_executor or execute_tool,
        )
        self._checkpointer = MemorySaver()
        self._graph = build_graph(checkpointer=self._checkpointer, deps=deps)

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
# 离线自测：假 LLM + 本地 MCP 订单库；覆盖查单 / 列单 / 推荐 / 闲聊 / 兜底 / 持久化
# ---------------------------------------------------------------------------
def _self_check() -> None:
    import mcp_order_server

    mcp_order_server._init_db()

    def fake_classify(messages: list[dict]) -> dict:
        """假分类器：按关键词返回意图 JSON，模拟 chat_json 的结构化输出。"""
        user = messages[-1]["content"]
        if any(k in user for k in ("订单", "单号", "物流", "快递", "so-", "查")):
            return {"intent": INTENT_ORDER, "reason": "订单相关"}
        if any(k in user for k in ("推荐", "产品", "商品", "键盘", "鼠标", "价格", "哪款", "介绍")):
            return {"intent": INTENT_PRODUCT, "reason": "商品相关"}
        return {"intent": INTENT_CHITCHAT, "reason": "寒暄"}

    def fake_chat(_messages: list[dict]) -> str:
        return "（假 LLM 应答）你好，我是客服助手。"

    agent = CustomerServiceAgent(classify_llm=fake_classify, chat_llm=fake_chat)

    # 1. 订单分支：抽到单号 → get_order，观察回填真实订单库内容
    first = agent.chat("帮我查一下 SO-20261101", thread_id="t1")
    assert first["intent"] == INTENT_ORDER, first["intent"]
    assert first["last_node"] == "order_node", first["last_node"]
    assert first["classify_source"] == "llm", first["classify_source"]
    assert "张伟" in first["tool_observation"] and "329.00" in first["tool_observation"]
    assert first["tool_calls"][0]["tool"] == "get_order"
    print("[t1 第 1 轮·查单]", f"意图={first['intent']} 来源={first['classify_source']}")
    print("  观察:", first["tool_observation"])

    # 2. 订单分支：无单号 → list_orders 列近期订单
    noid = agent.chat("我想看看最近的订单", thread_id="t1")
    assert noid["intent"] == INTENT_ORDER
    assert noid["tool_calls"][0]["tool"] == "list_orders", noid["tool_calls"]
    print("[t1 第 2 轮·列单]", f"工具={noid['tool_calls'][0]['tool']}")
    print("  回复:", noid["reply"])

    # 3. 产品分支：关键词推荐 → recommend_products
    prod = agent.chat("推荐一款键盘", thread_id="t1")
    assert prod["intent"] == INTENT_PRODUCT, prod["intent"]
    assert prod["last_node"] == "product_node"
    assert "键盘" in prod["reply"], prod["reply"]
    print("[t1 第 3 轮·推荐]", f"意图={prod['intent']}\n  回复: {prod['reply']}")

    # 4. 闲聊分支：新线程隔离，假 LLM 应答
    fresh = agent.chat("你好", thread_id="t2")
    assert fresh["intent"] == INTENT_CHITCHAT, fresh["intent"]
    assert fresh["last_node"] == "chat_node"
    assert "假 LLM" in fresh["reply"]
    print("[t2 新线程·闲聊]", f"意图={fresh['intent']} 轮次={fresh['turns']}（与 t1 隔离）")

    # 5. 未知单号兜底：不崩溃，返回未找到说明
    miss = agent.chat("查 SO-00000000", thread_id="t3")
    assert "未找到" in miss["tool_observation"], miss["tool_observation"]
    print("[t3 未知单号]", miss["tool_observation"])

    # 6. LLM 分类返回 None → 降级关键词规则，source=keyword
    def broken_classify(_messages: list[dict]) -> Optional[dict]:
        return None

    fallback = CustomerServiceAgent(classify_llm=broken_classify, chat_llm=fake_chat)
    deg = fallback.chat("推荐一款鼠标", thread_id="k1")
    assert deg["classify_source"] == "keyword", deg["classify_source"]
    assert deg["intent"] == INTENT_PRODUCT, deg["intent"]
    print("[降级兜底]", f"来源={deg['classify_source']} 意图={deg['intent']}")

    # 7. 快照读回：t1 三轮，历史 6 条
    snap = agent.snapshot("t1")
    assert snap.get("turns") == 3, snap
    assert len(snap.get("history", [])) == 6, snap
    print("[快照 t1]", f"turns={snap['turns']} history={len(snap['history'])} 条")

    print("\n=== 客服工作流自测通过：LLM 分类(可降级) + MCP 查单 + 本地推荐 + 闲聊 + 持久化 ===")


if __name__ == "__main__":
    try:
        _self_check()
    except AssertionError as exc:
        print(f"[自测失败] {exc}")
        raise
    except Exception as exc:  # 兜底：编译或调用异常给出可读提示，不裸奔堆栈
        print(f"[运行异常] {type(exc).__name__}: {exc}")
        raise
