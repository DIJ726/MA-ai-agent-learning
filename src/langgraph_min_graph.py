"""langgraph_min_graph.py — LangGraph 最小工作流（第 5 周周一产物）。

本周主题：用 LangGraph 搭建带条件分支的状态机工作流。今天先把三个核心概念跑通：

- **State（状态）**：跨节点共享的数据结构，所有节点读写同一份 state，而不是在函数间
  层层传参。本模块用 `TypedDict` 定义字段与类型。
- **Node（节点）**：一个普通函数，输入当前 state，返回「需要合并进 state 的字段更新」。
  节点之间不互相直接调用，只通过 state 交换数据。
- **Edge（边）**：节点间的路由规则。今天用固定边（`add_edge`）决定执行顺序；
  条件路由（`conditional_edges`）留给周二实现。

离线自测：不调用真实 LLM、不读取 .env，纯本地跑通一条线性图：
    normalize -> echo_reply

演进记录：
  - 周一：StateGraph 最小图，State / Node / Edge 概念落地，线性链路跑通并断言。

后续任务分工（本周排期，不在今天实现）：
  - 周二：条件路由，按意图把输入分流到不同节点。
  - 周三：Checkpointer 持久化状态，落地 langgraph_customer_service.py 客服工作流。
"""

from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, START, StateGraph


# ---------------------------------------------------------------------------
# State：跨节点共享的状态结构
# ---------------------------------------------------------------------------
class CustomerState(TypedDict):
    """客服工作流共享状态。

    字段说明：
        user_input: 用户原始输入。
        normalized: 规范化后的输入（去首尾空白、转小写）。
        reply: 节点生成的回复文本。
        steps: 已执行节点名的顺序记录，用于观察链路。
    """

    user_input: str
    normalized: str
    reply: str
    steps: list[str]


# ---------------------------------------------------------------------------
# Node：纯函数，读 state，返回要合并进 state 的字段更新
# ---------------------------------------------------------------------------
def normalize_node(state: CustomerState) -> dict:
    """规范化输入：去首尾空白、转小写，并记录本节点已执行。"""
    raw = state.get("user_input", "")
    return {
        "normalized": raw.strip().lower(),
        "steps": state.get("steps", []) + ["normalize"],
    }


def echo_reply_node(state: CustomerState) -> dict:
    """基于规范化输入生成一条占位回复（后续周次替换为 LLM / 工具调用）。"""
    normalized = state.get("normalized", "")
    reply = f"已收到你的消息：「{normalized}」（最小图演示，暂未接大模型）。"
    return {
        "reply": reply,
        "steps": state.get("steps", []) + ["echo_reply"],
    }


# ---------------------------------------------------------------------------
# 图组装：节点注册 + 固定边 + 编译
# ---------------------------------------------------------------------------
def build_graph():
    """组装并编译一条线性图：START -> normalize -> echo_reply -> END。"""
    builder = StateGraph(CustomerState)

    builder.add_node("normalize", normalize_node)
    builder.add_node("echo_reply", echo_reply_node)

    builder.add_edge(START, "normalize")
    builder.add_edge("normalize", "echo_reply")
    builder.add_edge("echo_reply", END)

    return builder.compile()


def run_demo(user_input: str = "  我想查一下订单 ") -> dict:
    """跑一遍最小图并返回最终 state。供自测与后续模块复用。"""
    graph = build_graph()
    return graph.invoke({"user_input": user_input, "normalized": "", "reply": "", "steps": []})


def _self_check() -> None:
    """离线自测：断言线性链路按约定顺序执行、字段正确合并。"""
    final = run_demo()

    expected_steps = ["normalize", "echo_reply"]
    assert final["steps"] == expected_steps, f"节点顺序不符：{final['steps']}"
    assert final["normalized"] == "我想查一下订单", f"规范化结果不符：{final['normalized']!r}"
    assert "我想查一下订单" in final["reply"], f"回复未包含规范化输入：{final['reply']!r}"

    print("=== LangGraph 最小图自测通过 ===")
    print(f"用户输入: 我想查一下订单")
    print(f"规范化:   {final['normalized']}")
    print(f"执行链路: {' -> '.join(final['steps'])} -> END")
    print(f"回复:     {final['reply']}")


if __name__ == "__main__":
    try:
        _self_check()
    except AssertionError as exc:
        print(f"[自测失败] {exc}")
        raise
    except Exception as exc:  # 兜底：编译或调用异常给出可读提示，不裸奔堆栈
        print(f"[运行异常] {type(exc).__name__}: {exc}")
        raise
