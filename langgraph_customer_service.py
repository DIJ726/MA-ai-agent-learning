"""langgraph_customer_service.py — LangGraph 客服工作流主脚本（第 5 周产物）。

本周主线：用 LangGraph 把「意图识别 → 分流处理 → 回复」编排成可持久化的状态工作流。

演进记录：
  - 周一：StateGraph 线性最小图（langgraph_min_graph.py）。
  - 周二：conditional_edges 条件路由三分支骨架（langgraph_intent_routing.py）。
  - 周三：Checkpointer 持久化会话状态，落地客服工作流主脚本（占位回复）。
  - 周四：分类节点接 LLM 做意图判定（失败降级关键词规则）；订单分支接既有
    MCP 查单工具（get_order / list_orders），产品分支接本地推荐工具
    recommend_products；闲聊分支接 LLM 应答，异常兜固定话术。
  - 周五：Human-in-the-loop（人工在环）。新增下单意图 order_create，走到
    confirm_node 时用 LangGraph ``interrupt()`` 中断等待人工确认；外部决策经
    ``Command(resume=...)`` 恢复，批准走占位下单、拒绝取消订单。中断期间图状态
    由 Checkpointer 保存，不自动放行。
  - 周六：补全条件分支与异常回退。normalize 后先判空输入 → empty_node 直接提示，
    不进分类 / 不调工具；未知意图仍兜底闲聊；三个工具节点（查单 / 推荐 / 下单）
    把工具调用包进兜底，工具抛异常时回可读错误话术，不裸奔堆栈、不误报成功。

周四链路：``normalize → classify(LLM 判定/关键词兜底) →
(订单 / 产品 / 闲聊) → finalize``。

周五链路（下单分支）：``normalize → classify → confirm_node(interrupt 中断) →
[批准 approved_node / 拒绝 rejected_node] → finalize``。

周六链路（空输入 / 工具异常兜底）：
``normalize → route_empty → [empty_node / classify → …] → finalize``；
工具节点内部 ``_safe_invoke`` 兜住工具异常，回退错误话术。

Human-in-the-loop 要点（探针实测，LangGraph 1.2.24）：
  - 节点内 ``decision = interrupt(payload)``：首次执行到这里图暂停，返回值带
    ``__interrupt__``，payload 可从 ``graph.get_state(config).tasks[*].interrupts[*].value``
    读回；此时 decision / reply 尚未落盘。
  - 人工决策后 ``graph.invoke(Command(resume=decision), config)`` 恢复，节点从
    ``interrupt()`` 处继续，``interrupt()`` 返回 resume 传入的值。
  - 批准 / 拒绝由条件边分流；非批准一律按拒绝处理，避免默认放行。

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

边界说明（周五）：批准后的下单是本地占位工具 create_order，只生成占位订单号，未接
真实库存 / 支付 / 订单创建；人工决策由外部 resume 传入，图在中断处等待，不会自动批准。
"""

from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

import chat_with_llm
from tools import TOOL_REGISTRY, Tool, execute_tool

# ---------------------------------------------------------------------------
# 意图常量与关键词兜底规则（LLM 不可用 / 解析失败时回退到这套规则）
# ---------------------------------------------------------------------------
INTENT_ORDER = "order_query"
INTENT_PRODUCT = "product_recommend"
INTENT_CHITCHAT = "chitchat"
INTENT_ORDER_CREATE = "order_create"

_ORDER_CREATE_KEYWORDS = ("下单", "购买", "买", "拍", "预订", "订一台", "来一台", "我要买")
_ORDER_KEYWORDS = ("订单", "单号", "物流", "快递", "so-", "查询", "查一下")
_PRODUCT_KEYWORDS = ("推荐", "产品", "商品", "价格", "报价", "键盘", "鼠标", "哪款", "介绍")

INTENT_TO_NODE = {
    INTENT_ORDER: "order_node",
    INTENT_PRODUCT: "product_node",
    INTENT_CHITCHAT: "chat_node",
    INTENT_ORDER_CREATE: "confirm_node",
}

_INTENT_SYSTEM_PROMPT = (
    "你是电商客服的意图分类器。只把用户消息归到以下四类之一：\n"
    f"- {INTENT_ORDER}：查询订单、单号、物流、快递、售后进度。\n"
    f"- {INTENT_PRODUCT}：咨询、推荐、比较商品 / 产品 / 价格。\n"
    f"- {INTENT_ORDER_CREATE}：明确要购买、下单、拍单、订一台商品。\n"
    f"- {INTENT_CHITCHAT}：寒暄、闲聊、与订单和商品无关的内容。\n"
    '只输出 JSON：{"intent": "四选一", "reason": "一句话理由"}。'
)

_CHAT_SYSTEM_PROMPT = (
    "你是友好的电商客服，回答简洁；主要协助查订单、推荐产品，不编造不存在的订单或商品。"
)

# 订单号形如 SO-20261101（大小写不敏感）
_ORDER_ID_PATTERN = re.compile(r"so-\d+", re.IGNORECASE)

# 人工批准认可的表达；其余一律按拒绝处理，避免默认放行
_APPROVE_WORDS = {"approve", "yes", "true", "1", "确认", "同意", "批准", "可以"}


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


def create_order(arguments: dict[str, Any]) -> str:
    """占位下单工具：人工批准后登记占位订单号；未接真实库存 / 支付，结果以文本回传。"""
    summary = str(arguments.get("summary", "")).strip()
    order_no = "SO-PENDING-" + uuid.uuid4().hex[:6].upper()
    return f"占位订单 {order_no} 已登记（人工已批准，未接真实库存 / 支付）：{summary}"


def _safe_invoke(
    tool_executor: Callable[[str, dict[str, Any]], str],
    name: str,
    arguments: dict[str, Any],
) -> tuple[str, dict[str, str], Optional[str]]:
    """工具调用兜底：执行器抛异常时转可读错误文本，不把异常抛断整轮流程。

    Returns:
        (observation, record, error):
        observation 为工具返回文本；异常时是兜底错误话术。
        record 为 tool_calls 里的登记条目（含 ``error`` 键仅在异常时）。
        error 为 None 表示调用正常；否则是 ``异常类型: 消息``。
    """
    record: dict[str, str] = {
        "tool": name,
        "arguments": json.dumps(arguments, ensure_ascii=False),
    }
    try:
        observation = tool_executor(name, arguments)
        return observation, record, None
    except Exception as exc:  # noqa: BLE001 - 对齐 execute_tool / MCP 桥接的文本兜底
        error = f"{type(exc).__name__}: {exc}"
        record["error"] = error
        return f"工具 {name} 暂时不可用：{error}，请稍后再试。", record, error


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
        decision: 下单人工确认结果，``approve`` / ``reject``；中断等待期间未落盘。
        order_summary: 待确认下单摘要，供中断 payload 与批准后下单工具复用。
        history: 跨轮累积的问答历史，元素为 ``{"role": ..., "content": ...}``。
        turns: 已完成的轮次计数。
        steps: 本轮节点链路（仅本轮，不跨轮累积）。
        route_note: 兜底 / 备注标记，如 ``empty_input`` / ``tool_error``；
        正常分支为空字符串。
    """

    user_input: str
    normalized: str
    intent: str
    classify_source: str
    reply: str
    last_node: str
    tool_observation: str
    tool_calls: list[dict[str, str]]
    decision: str
    order_summary: str
    history: list[dict[str, str]]
    turns: int
    steps: list[str]
    route_note: str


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

    if "create_order" not in TOOL_REGISTRY:
        TOOL_REGISTRY["create_order"] = Tool(
            name="create_order",
            description="人工批准后登记占位订单；未接真实库存 / 支付。",
            parameters={
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "待下单商品 / 需求摘要"}
                },
                "required": ["summary"],
            },
            func=create_order,
        )


# ---------------------------------------------------------------------------
# Node：纯函数，读 state，返回要合并进 state 的字段更新（依赖经闭包注入）
# ---------------------------------------------------------------------------
def _classify_keyword(normalized: str) -> str:
    """离线关键词规则识别意图；先命中先归类，未命中归闲聊。下单意图优先于查单 / 推荐。"""
    text = normalized
    if any(kw in text for kw in _ORDER_CREATE_KEYWORDS):
        return INTENT_ORDER_CREATE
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
        """订单分支：抽到单号查具体一单；否则列近期订单并提示补单号。

        工具调用经 ``_safe_invoke`` 兜底：执行器抛异常时回可读错误话术，
        不裸奔堆栈，也不误报查到订单。
        """
        raw = state.get("user_input", "")
        calls: list[dict[str, str]] = []
        note = ""
        match = _ORDER_ID_PATTERN.search(raw)
        if match:
            order_id = match.group(0).upper()
            observation, record, error = _safe_invoke(
                deps.tool_executor, "get_order", {"order_id": order_id}
            )
            calls.append(record)
            reply = observation
        else:
            observation, record, error = _safe_invoke(
                deps.tool_executor, "list_orders", {"limit": 5}
            )
            calls.append(record)
            if error is None:
                reply = "你还没有提供订单号，以下是近期订单；告诉我单号我再帮你细查：\n" + observation
            else:
                reply = observation
        if error is not None:
            note = "tool_error"
        return {
            "reply": reply,
            "last_node": "order_node",
            "tool_observation": observation,
            "tool_calls": calls,
            "route_note": note,
        }

    def product_node(state: CustomerState) -> dict[str, Any]:
        """产品分支：按关键词调用本地推荐工具；工具异常回兜底话术。"""
        query = state.get("normalized", "")
        observation, record, error = _safe_invoke(
            deps.tool_executor, "recommend_products", {"query": query}
        )
        return {
            "reply": observation,
            "last_node": "product_node",
            "tool_observation": observation,
            "tool_calls": [record],
            "route_note": "tool_error" if error is not None else "",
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

    def empty_node(state: CustomerState) -> dict[str, Any]:
        """空输入分支：不进分类、不调工具，直接回友好提示。"""
        return {
            "reply": "你还没有说具体需求；可以告诉我订单号、想了解的商品，或直接描述问题。",
            "last_node": "empty_node",
            "tool_observation": "",
            "tool_calls": [],
            "route_note": "empty_input",
        }

    def confirm_node(state: CustomerState) -> dict[str, Any]:
        """下单确认中断节点：interrupt 暂停等待人工决策；恢复后拿到审批结果。

        首次执行到 ``interrupt`` 图即暂停，payload 暴露待确认摘要；人工决策经
        ``Command(resume=...)`` 传回，``interrupt()`` 返回该值。非批准一律按拒绝处理。
        """
        summary = f"待确认下单：{state.get('user_input', '').strip()}"
        raw = interrupt({"action": "confirm_order", "summary": summary})
        decision = "approve" if str(raw).strip().lower() in _APPROVE_WORDS else "reject"
        return {"decision": decision, "order_summary": summary, "last_node": "confirm_node"}

    def approved_node(state: CustomerState) -> dict[str, Any]:
        """批准分支：调用占位下单工具登记订单（未接真实库存 / 支付）。

        下单工具异常时回「下单未成功」话术，不能在失败时误报订单已登记。
        """
        summary = state.get("order_summary", "")
        observation, record, error = _safe_invoke(
            deps.tool_executor, "create_order", {"summary": summary}
        )
        if error is not None:
            reply = f"下单未成功：{error}，请稍后重试或联系人工。"
        else:
            reply = observation
        return {
            "reply": reply,
            "last_node": "approved_node",
            "tool_observation": observation,
            "tool_calls": [record],
            "route_note": "tool_error" if error is not None else "",
        }

    def rejected_node(state: CustomerState) -> dict[str, Any]:
        """拒绝分支：取消下单，不调用任何下单工具。"""
        return {
            "reply": "已人工拒绝，订单未创建。",
            "last_node": "rejected_node",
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
        last = state.get("last_node", "")
        steps = ["normalize"]
        if last != "empty_node":
            steps.append("classify")
        steps += [last, "finalize"]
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
        "empty_node": empty_node,
        "confirm_node": confirm_node,
        "approved_node": approved_node,
        "rejected_node": rejected_node,
        "finalize": finalize_node,
    }


# ---------------------------------------------------------------------------
# 条件路由：读 state 返回目标节点名
# ---------------------------------------------------------------------------
def route_empty(state: CustomerState) -> str:
    """规范化后分支：空输入直接去 empty_node 提示，否则进意图分类。"""
    return "empty_node" if not state.get("normalized", "").strip() else "classify"


def route_by_intent(state: CustomerState) -> str:
    """条件边路由函数：按意图返回对应处理节点名；未知意图兜底闲聊。"""
    return INTENT_TO_NODE.get(state.get("intent", ""), "chat_node")


def route_confirm(state: CustomerState) -> str:
    """确认节点后的分流：批准走下单占位，其余一律走拒绝取消。"""
    return "approved_node" if state.get("decision") == "approve" else "rejected_node"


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
    builder.add_conditional_edges("normalize", route_empty)
    builder.add_conditional_edges("classify", route_by_intent)

    builder.add_edge("order_node", "finalize")
    builder.add_edge("product_node", "finalize")
    builder.add_edge("chat_node", "finalize")
    builder.add_edge("empty_node", "finalize")

    builder.add_conditional_edges("confirm_node", route_confirm)
    builder.add_edge("approved_node", "finalize")
    builder.add_edge("rejected_node", "finalize")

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

        # 下单分支会在 confirm_node 中断；查看待确认摘要后，按人工决策恢复::

        pending = agent.chat("我要买一把机械键盘", thread_id="u1")
        agent.pending_interrupt("u1")          # {'action': 'confirm_order', 'summary': ...}
        agent.resume("approve", thread_id="u1")  # 批准 → 占位下单；reject → 取消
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

    def resume(self, decision: str, thread_id: str = "default") -> dict[str, Any]:
        """人工决策后恢复中断的图；``decision`` 为 approve / reject（或等价认可表达）。"""
        config = {"configurable": {"thread_id": thread_id}}
        return self._graph.invoke(Command(resume=decision), config=config)

    def pending_interrupt(self, thread_id: str = "default") -> Optional[dict[str, Any]]:
        """读取当前等待人工确认的中断 payload；无中断时返回 None。"""
        config = {"configurable": {"thread_id": thread_id}}
        state = self._graph.get_state(config)
        for task in state.tasks:
            for item in getattr(task, "interrupts", []) or []:
                return getattr(item, "value", item)
        return None


# ---------------------------------------------------------------------------
# 离线自测：假 LLM + 本地 MCP 订单库；覆盖查单 / 列单 / 推荐 / 闲聊 / 兜底 / 持久化
# ---------------------------------------------------------------------------
def _self_check() -> None:
    import mcp_order_server

    mcp_order_server._init_db()

    def fake_classify(messages: list[dict]) -> dict:
        """假分类器：按关键词返回意图 JSON，模拟 chat_json 的结构化输出。"""
        user = messages[-1]["content"]
        if any(k in user for k in ("下单", "购买", "买", "拍", "预订", "订一台", "来一台", "我要买")):
            return {"intent": INTENT_ORDER_CREATE, "reason": "下单意图"}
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

    # 8. 下单分支：首次 invoke 在 confirm_node 中断，等待人工确认
    pending = agent.chat("我要买一把机械键盘", thread_id="t4")
    assert pending["intent"] == INTENT_ORDER_CREATE, pending["intent"]
    assert "__interrupt__" in pending, sorted(pending.keys())
    payload = agent.pending_interrupt("t4")
    assert payload and payload["action"] == "confirm_order", payload
    assert "键盘" in payload["summary"], payload
    print("[t4 下单·中断]", "等待人工确认:", payload["summary"])

    # 中断期间快照未落盘 decision / reply，图停在确认节点等待恢复
    mid = agent.snapshot("t4")
    assert not mid.get("decision"), mid
    assert not mid.get("reply"), mid

    # 9. 人工批准 → 恢复走占位下单工具
    approved = agent.resume("approve", thread_id="t4")
    assert approved["decision"] == "approve", approved["decision"]
    assert approved["last_node"] == "approved_node"
    assert "占位订单" in approved["reply"] and "已登记" in approved["reply"], approved["reply"]
    print("[t4 批准]", approved["reply"])

    # 10. 另一线程：人工拒绝 → 取消下单，不调用任何下单工具
    agent.chat("拍一个无线鼠标", thread_id="t5")
    rejected = agent.resume("reject", thread_id="t5")
    assert rejected["decision"] == "reject", rejected["decision"]
    assert rejected["last_node"] == "rejected_node"
    assert "未创建" in rejected["reply"], rejected["reply"]
    assert rejected["tool_calls"] == [], rejected["tool_calls"]
    print("[t5 拒绝]", rejected["reply"])

    # 11. 空输入：直接 empty_node 提示，不进分类、不调工具
    empty = agent.chat("   ", thread_id="e1")
    assert empty["last_node"] == "empty_node", empty["last_node"]
    assert empty["tool_calls"] == [], empty["tool_calls"]
    assert empty["route_note"] == "empty_input", empty["route_note"]
    assert "具体需求" in empty["reply"], empty["reply"]
    print("[e1 空输入]", empty["reply"])

    # 12. 工具执行器抛异常：查单节点兜错误话术，不崩溃、不误报查到订单
    def flaky_executor(name: str, arguments: dict[str, Any]) -> str:
        raise RuntimeError("订单库连接断开")

    flaky = CustomerServiceAgent(
        classify_llm=fake_classify, chat_llm=fake_chat, tool_executor=flaky_executor
    )
    down = flaky.chat("帮我查一下 SO-20261101", thread_id="f1")
    assert down["last_node"] == "order_node", down["last_node"]
    assert "暂时不可用" in down["reply"], down["reply"]
    assert down["route_note"] == "tool_error", down["route_note"]
    assert "error" in down["tool_calls"][0], down["tool_calls"]
    print("[f1 查单工具异常兜底]", down["reply"])

    # 13. 批准后下单工具异常：回「下单未成功」，不能误报订单已登记
    flaky.chat("我要买一把机械键盘", thread_id="f2")
    fail_order = flaky.resume("approve", thread_id="f2")
    assert fail_order["last_node"] == "approved_node", fail_order["last_node"]
    assert "下单未成功" in fail_order["reply"], fail_order["reply"]
    assert "已登记" not in fail_order["reply"], fail_order["reply"]
    print("[f2 下单失败兜底]", fail_order["reply"])

    print("\n=== 客服工作流自测通过：LLM 分类(可降级) + MCP 查单 + 本地推荐 + 闲聊 + 持久化 + HITL 人工确认 + 空输入/工具异常兜底 ===")


if __name__ == "__main__":
    try:
        _self_check()
    except AssertionError as exc:
        print(f"[自测失败] {exc}")
        raise
    except Exception as exc:  # 兜底：编译或调用异常给出可读提示，不裸奔堆栈
        print(f"[运行异常] {type(exc).__name__}: {exc}")
        raise
