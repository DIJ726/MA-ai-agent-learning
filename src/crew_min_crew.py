"""crew_min_crew.py — CrewAI 风格最小多智能体骨架（第 6 周周一产物）。

本周主题：CrewAI 多智能体 + RAG 系统。今天先把多智能体分工协作的核心概念跑通，
对齐 CrewAI 的四个抽象：

- **Agent（智能体）**：一个有角色定位的执行者，带 `role`（角色）、`goal`（目标）、
  `backstory`（背景）和可替换的 LLM 调用器。
- **Task（任务）**：分配给某个 Agent 的一项具体工作，含 `description`（任务描述）、
  `expected_output`（期望产出）；执行后把结果回填到 `output`。
- **Crew（编组）**：一组 Agent + 一组 Task，定义它们怎么协作。
- **Process（流程）**：任务编排方式。今天只实现 `sequential`（按任务顺序依次执行，
  上游产出作为下游上下文）；`hierarchical`（主管 Agent 分派）留到后续再做。

设计约定（沿用本仓库既有风格）：
- LLM 依赖可注入：`Agent.llm` 传 None 时走默认 `chat_with_llm.chat_completion`；
  自测时注入假调用器，不发起真实 HTTP、不读取密钥。
- 异常文本兜底：某个 Agent 的 LLM 调用抛异常时，该任务回可读错误话术，不把整条
  协作链打断（对齐 `tools.execute_tool` / `_safe_invoke` 的兜底思路）。
- 默认 LLM 在调用时才懒加载，避免 import 本模块就读取 `.env`。

离线自测：python crew_min_crew.py（假 LLM 跑通「研究员 → 撰稿人」顺序协作 + 异常兜底）。

演进记录：
  - 周一：Agent / Task / Crew / sequential Process 抽象落地，两角色顺序协作跑通并断言。

后续任务分工（本周排期，不在今天实现）：
  - 多智能体工具复用、角色间评审 / 返工回路；
  - RAG：知识库切块、embedding 检索、检索结果进生成上下文；
  - 视需要再评估是否引入官方 `crewai` 框架（当前未安装，依赖较重）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

# LLM 调用签名：messages 为 OpenAI 格式消息列表，返回回复文本。
LlmFn = Callable[[list[dict[str, str]]], str]


def _default_llm(messages: list[dict[str, str]]) -> str:
    """默认 LLM：调用既有 LLM 层；函数内懒加载，import 本模块时不读 .env。"""
    from chat_with_llm import chat_completion

    return chat_completion(messages)


# ---------------------------------------------------------------------------
# 数据结构：Agent / Task
# ---------------------------------------------------------------------------
@dataclass
class Agent:
    """一个有角色定位的智能体执行者。

    属性:
        role: 角色名 / 职责定位，如「研究员」「撰稿人」。
        goal: 该 Agent 要达成的目标，写进系统提示。
        backstory: 背景设定，补充角色经验 / 立场；可为空串。
        llm: 可注入的 LLM 调用器；None 时用默认实现。
    """

    role: str
    goal: str
    backstory: str = ""
    llm: Optional[LlmFn] = None


@dataclass
class Task:
    """分配给某个 Agent 的一项任务。

    属性:
        description: 任务描述，告诉角色要做什么。
        agent: 绑定的执行 Agent。
        expected_output: 期望产出形式，写进系统提示作约束。
        output: 执行后回填的产出文本；未执行时为空串。
    """

    description: str
    agent: Agent
    expected_output: str = ""
    output: str = ""


# ---------------------------------------------------------------------------
# 消息组装
# ---------------------------------------------------------------------------
def _build_messages(task: Task, inputs: str, upstream: list[str]) -> list[dict[str, str]]:
    """把角色设定、任务、原始输入与上游产出组装成 messages。

    Args:
        task: 当前任务。
        inputs: 本轮编组的原始输入。
        upstream: 已完成任务的产出文本列表（顺序即执行顺序）。
    """
    a = task.agent
    system_parts = [f"你是{a.role}。"]
    if a.goal:
        system_parts.append(f"目标：{a.goal}。")
    if a.backstory:
        system_parts.append(f"背景：{a.backstory}。")
    if task.expected_output:
        system_parts.append(f"期望产出：{task.expected_output}。")

    user_parts = [f"任务：{task.description}"]
    if inputs.strip():
        user_parts.append(f"原始输入：{inputs.strip()}")
    if upstream:
        user_parts.append("上游已完成的产出：\n" + "\n".join(f"- {item}" for item in upstream))

    return [
        {"role": "system", "content": " ".join(system_parts)},
        {"role": "user", "content": "\n".join(user_parts)},
    ]


# ---------------------------------------------------------------------------
# 编组：Crew + sequential Process
# ---------------------------------------------------------------------------
@dataclass
class Crew:
    """一组 Agent 与 Task 的协作编组。

    属性:
        agents: 编组内注册的 Agent 列表。
        tasks: 待执行任务列表。
        process: 编排方式；当前仅支持 ``sequential``。
    """

    agents: list[Agent]
    tasks: list[Task]
    process: str = "sequential"

    def _validate(self) -> None:
        """前置校验：流程类型受支持；每个任务绑定的 Agent 已在编组内注册。"""
        if self.process != "sequential":
            raise ValueError(f"当前仅支持 sequential 流程，收到：{self.process!r}（hierarchical 留后续）")
        registered = {a.role for a in self.agents}
        for task in self.tasks:
            if task.agent.role not in registered:
                raise ValueError(f"任务绑定的 Agent {task.agent.role!r} 不在编组注册列表中")

    def kickoff(self, inputs: str = "") -> dict[str, Any]:
        """按 sequential 流程依次执行任务，上游产出追加为下游上下文。

        Returns:
            {
                "final_output": 最后一个任务的产出文本,
                "steps": 依次执行的角色名列表,
                "task_outputs": [{ "role", "output" }, ...],
            }
        """
        self._validate()

        upstream: list[str] = []
        steps: list[str] = []
        task_outputs: list[dict[str, str]] = []

        for task in self.tasks:
            messages = _build_messages(task, inputs, upstream)
            llm = task.agent.llm or _default_llm
            try:
                reply = llm(messages)
            except Exception as exc:  # noqa: BLE001 - 单角色异常不打断整条协作链
                reply = f"【{task.agent.role} 暂时不可用】{type(exc).__name__}: {exc}，本轮产出缺失。"

            task.output = reply
            steps.append(task.agent.role)
            task_outputs.append({"role": task.agent.role, "output": reply})
            upstream.append(reply)

        final_output = self.tasks[-1].output if self.tasks else ""
        return {"final_output": final_output, "steps": steps, "task_outputs": task_outputs}


# ---------------------------------------------------------------------------
# 离线自测
# ---------------------------------------------------------------------------
def _self_check() -> None:
    """断言顺序协作、上游上下文传递、单角色异常兜底、前置校验。"""

    # 记录每个假 LLM 收到的消息，便于断言上下文传递。
    calls: list[dict[str, Any]] = []

    def fake_llm(role: str, reply: str) -> LlmFn:
        def _llm(messages: list[dict[str, str]]) -> str:
            calls.append({"role": role, "messages": messages})
            return reply

        return _llm

    # 1) 正常链路：研究员先产出要点，撰稿人基于上游成稿。
    researcher = Agent(
        role="研究员",
        goal="围绕给定主题提炼事实要点",
        backstory="擅长检索与归纳，输出简洁要点。",
        llm=fake_llm("研究员", "事实要点：该方案成本低、可离线自测、依赖可控。"),
    )
    writer = Agent(
        role="撰稿人",
        goal="把研究要点整理成通顺成稿",
        backstory="负责润色与成文，不引入未在研究结论里出现的新事实。",
        llm=fake_llm("撰稿人", "成稿：结合研究结论，建议先以轻量骨架跑通协作，再按需引入重框架。"),
    )

    research_task = Task(
        description="提炼主题相关的关键事实",
        agent=researcher,
        expected_output="三条以内的要点列表",
    )
    write_task = Task(
        description="基于研究要点撰写一段成稿",
        agent=writer,
        expected_output="一段连贯成稿",
    )

    crew = Crew(agents=[researcher, writer], tasks=[research_task, write_task])
    result = crew.kickoff(inputs="多智能体协作骨架")

    assert result["steps"] == ["研究员", "撰稿人"], f"执行顺序不符：{result['steps']}"
    assert research_task.output, "研究员产出为空"
    assert write_task.output, "撰稿人产出为空"

    # 下游撰稿人必须在消息里看到研究员的产出（上下文传递）。
    writer_messages = next(c["messages"] for c in calls if c["role"] == "撰稿人")
    writer_user = "\n".join(m["content"] for m in writer_messages if m["role"] == "user")
    assert research_task.output in writer_user, "撰稿人上下文未包含研究员产出"
    assert result["final_output"] == write_task.output, "最终产出应为最后一个任务的结果"

    # 2) 异常兜底：研究员 LLM 抛错，回兜底话术，链路仍继续到撰稿人。
    def broken_llm(_messages: list[dict[str, str]]) -> str:
        raise RuntimeError("调研服务连接断开")

    flaky = Agent(role="调研员", goal="采集资料", llm=broken_llm)
    backup_writer = Agent(
        role="撰稿人",
        goal="成文",
        llm=fake_llm("撰稿人", "成稿：上游资料缺失，仅按已知信息成文。"),
    )
    flaky_crew = Crew(
        agents=[flaky, backup_writer],
        tasks=[Task("采集资料", flaky), Task("成文", backup_writer)],
    )
    flaky_result = flaky_crew.kickoff(inputs="测试异常")
    assert flaky_result["steps"] == ["调研员", "撰稿人"], f"异常链路顺序不符：{flaky_result['steps']}"
    assert "暂时不可用" in flaky_result["task_outputs"][0]["output"], "异常角色未回兜底话术"
    assert "上游资料缺失" in flaky_result["final_output"], "下游未在兜底后继续成文"

    # 3) 前置校验：任务绑定未注册的 Agent，应抛 ValueError。
    outsider = Agent(role="外来者", goal="不在编组内")
    bad_crew = Crew(agents=[researcher], tasks=[Task("试探", outsider)])
    try:
        bad_crew.kickoff()
    except ValueError:
        pass
    else:
        raise AssertionError("未注册 Agent 应当被前置校验拦截")

    print("=== CrewAI 风格最小编组自测通过：sequential 顺序协作 + 上下文传递 + 异常兜底 + 校验 ===")
    print(f"原始输入: 多智能体协作骨架")
    print(f"执行链路: {' -> '.join(result['steps'])}")
    for item in result["task_outputs"]:
        print(f"[{item['role']}] {item['output']}")
    print(f"最终产出: {result['final_output']}")


if __name__ == "__main__":
    try:
        _self_check()
    except AssertionError as exc:
        print(f"[自测失败] {exc}")
        raise
    except Exception as exc:  # 兜底：组装或调用异常给出可读提示，不裸奔堆栈
        print(f"[运行异常] {type(exc).__name__}: {exc}")
        raise
