"""crew_agent_tooluse.py — CrewAI 风格 Agent 接工具注册表与记忆模块（第 6 周周三产物）。

主题：给 sequential 编组里的角色补「能动手、有记性」，对齐 CrewAI 的
``Agent(tools=[...])`` 与 Agent 自带 memory：

- tools：角色只允许用自己清单里的工具，执行路由到 ``tools.execute_tool``；
- memory：角色带 ``memory.AgentMemory``，开工前召回长期事实，收工后写短期对话。

复用：角色 / 任务 / 消息组装 / 默认 LLM 沿用 ``crew_min_crew``；ReAct 解析沿用
``min_agent.parse_react_step``；异常兜底沿用 ``execute_tool`` 与周一话术。
RAG 留本周后段。离线自测：python crew_agent_tooluse.py。
"""

from __future__ import annotations

import textwrap
from dataclasses import dataclass, field
from typing import Any

from crew_min_crew import Agent, Task, _build_messages, _default_llm
from memory import AgentMemory
from min_agent import DEFAULT_SYSTEM_PROMPT, ReActStep, parse_react_step
from tools import TOOL_REGISTRY, execute_tool

NL = chr(10)  # 换行符，避免源码里堆换行字面量
DEFAULT_MAX_STEPS = 4


def _tools_catalog(agent: "ToolAgent") -> str:
    """按授权清单生成工具说明；无授权时明确告知不能调工具。"""
    if not agent.tools:
        return "本角色没有授权任何工具，请直接给出 Final Answer。"
    lines = ["本角色可用工具（Action 必须从下列名称中选择，不得使用其他工具）："]
    for name in agent.tools:
        tool = TOOL_REGISTRY[name]
        params = ", ".join(tool.parameters.get("properties", {}).keys()) or "无参数"
        lines.append(f"- {tool.name}：{tool.description}（参数：{params}）")
    return NL.join(lines)


@dataclass
class ToolAgent(Agent):
    """带工具白名单与记忆门面的 Agent；tools 空表示不调工具。"""

    tools: list[str] = field(default_factory=list)
    memory: AgentMemory | None = None
    max_steps: int = DEFAULT_MAX_STEPS

    def ensure_memory(self) -> AgentMemory:
        """取记忆门面；未注入时新建纯内存实例（不落盘）。"""
        if self.memory is None:
            self.memory = AgentMemory()
        return self.memory

    def _system_prompt(self, task: Task, recall: str) -> str:
        """系统提示：ReAct 格式 + 授权工具 + 角色设定 + 长期记忆召回。"""
        parts = [DEFAULT_SYSTEM_PROMPT, _tools_catalog(self)]
        role_lines = [f"你是{self.role}。"]
        if self.goal:
            role_lines.append(f"目标：{self.goal}。")
        if self.backstory:
            role_lines.append(f"背景：{self.backstory}。")
        if task.expected_output:
            role_lines.append(f"期望产出：{task.expected_output}。")
        parts.append(" ".join(role_lines))
        if recall:
            parts.append("已知长期记忆（仅作参考，不要臆造）：" + NL + recall)
        return NL + NL.join(parts)

    @staticmethod
    def _user_content(task: Task, inputs: str, upstream: list[str]) -> str:
        """用户消息：任务 + 原始输入 + 上游产出（形状沿用周一 user 段）。"""
        user_parts = [f"任务：{task.description}"]
        if inputs.strip():
            user_parts.append(f"原始输入：{inputs.strip()}")
        if upstream:
            user_parts.append("上游已完成的产出：" + NL + NL.join(f"- {item}" for item in upstream))
        return NL.join(user_parts)

    def _execute_action(self, step: ReActStep, blocked: list[dict[str, Any]]) -> str:
        """按授权执行：越权拒绝且不执行，缺工具名提示，授权内走注册表兜底。"""
        if not step.action:
            return "本轮没有给出 Action 工具名，无法执行。"
        if step.action not in self.tools:
            blocked.append(
                {"role": self.role, "action": step.action, "arguments": step.action_input or {}}
            )
            allowed = ", ".join(self.tools) if self.tools else "无"
            return f"无权调用工具 {step.action}：本角色仅授权 {allowed}。请用已授权工具或直接给出 Final Answer。"
        return execute_tool(step.action, step.action_input or {})

    def run_task(self, task: Task, inputs: str = "", upstream: list[str] | None = None) -> dict[str, Any]:
        """按 ReAct 循环完成一个任务，回填 task.output；返回 answer / steps / tool_calls / blocked。"""
        upstream = upstream or []
        memory = self.ensure_memory()
        recall = memory.recall_relevant(f"{task.description} {inputs}")
        messages: list[dict[str, str]] = [
            {"role": "system", "content": self._system_prompt(task, recall)}
        ]
        messages.extend(memory.short.to_messages())
        user_content = self._user_content(task, inputs, upstream)
        messages.append({"role": "user", "content": user_content})
        memory.short.add_user(user_content)

        llm = self.llm or _default_llm
        steps: list[ReActStep] = []
        tool_calls: list[dict[str, Any]] = []
        blocked: list[dict[str, Any]] = []
        answer = ""

        for _ in range(self.max_steps):
            try:
                raw = llm(messages)
            except Exception as exc:  # noqa: BLE001 - 单角色异常不打断整条协作链
                answer = f"【{self.role} 暂时不可用】{type(exc).__name__}: {exc}，本轮产出缺失。"
                break

            step = parse_react_step(raw)
            steps.append(step)
            if step.is_final:
                answer = (step.final_answer or "").strip()
                break

            before = len(blocked)
            observation = self._execute_action(step, blocked)
            step.observation = observation
            if step.action and len(blocked) == before:
                tool_calls.append(
                    {
                        "role": self.role,
                        "action": step.action,
                        "arguments": step.action_input or {},
                        "observation": observation,
                    }
                )
            messages.append({"role": "assistant", "content": raw})
            messages.append({"role": "user", "content": f"Observation: {observation}"})

        if not answer:
            # 步数用尽：取最后一次思考，不伪造答案
            answer = steps[-1].thought if steps and steps[-1].thought else "达到最大循环步数，仍未给出最终答案。"

        task.output = answer
        memory.short.add_assistant(answer)
        return {"answer": answer, "steps": steps, "tool_calls": tool_calls, "blocked": blocked}


@dataclass
class ToolCrew:
    """sequential 编组：ToolAgent 跑工具循环，普通 Agent 沿用周一单次调用。"""

    agents: list[Agent]
    tasks: list[Task]
    process: str = "sequential"

    def _validate(self) -> None:
        """校验流程、角色注册、授权工具存在、循环上限合法。"""
        if self.process != "sequential":
            raise ValueError(f"当前仅支持 sequential 流程，收到：{self.process!r}（hierarchical 留后续）")
        registered = {a.role for a in self.agents}
        for task in self.tasks:
            if task.agent.role not in registered:
                raise ValueError(f"任务绑定的 Agent {task.agent.role!r} 不在编组注册列表中")
        for agent in self.agents:
            if not isinstance(agent, ToolAgent):
                continue
            unknown = [name for name in agent.tools if name not in TOOL_REGISTRY]
            if unknown:
                raise ValueError(f"角色 {agent.role!r} 授权了注册表中不存在的工具：{unknown}")
            if agent.max_steps < 1:
                raise ValueError(f"角色 {agent.role!r} 的 max_steps 必须 ≥ 1，收到：{agent.max_steps}")

    def kickoff(self, inputs: str = "") -> dict[str, Any]:
        """按 sequential 执行，上游产出作为下游上下文；返回终稿 / 链路 / 调用与越权记录。"""
        self._validate()
        upstream: list[str] = []
        steps: list[str] = []
        task_outputs: list[dict[str, Any]] = []
        all_calls: list[dict[str, Any]] = []
        all_blocked: list[dict[str, Any]] = []

        for task in self.tasks:
            agent = task.agent
            if isinstance(agent, ToolAgent):
                result = agent.run_task(task, inputs, upstream)
                all_calls.extend(result["tool_calls"])
                all_blocked.extend(result["blocked"])
                call_count = len(result["tool_calls"])
            else:
                # 普通角色：沿用周一的一次性消息组装与调用（无工具、无记忆）
                llm = agent.llm or _default_llm
                try:
                    task.output = llm(_build_messages(task, inputs, upstream))
                except Exception as exc:  # noqa: BLE001 - 兜底话术，链路继续
                    task.output = f"【{agent.role} 暂时不可用】{type(exc).__name__}: {exc}，本轮产出缺失。"
                call_count = 0

            steps.append(agent.role)
            task_outputs.append({"role": agent.role, "output": task.output, "tool_calls": call_count})
            upstream.append(task.output)

        return {
            "final_output": self.tasks[-1].output if self.tasks else "",
            "steps": steps,
            "task_outputs": task_outputs,
            "tool_calls": all_calls,
            "blocked_calls": all_blocked,
        }


def _block(text: str) -> str:
    """三引号块文本去公共缩进，得到假 LLM 的「一轮输出」。"""
    return textwrap.dedent(text).strip()


def _fake(replies: list[str]):
    """按序吐预设回复的假 LLM 工厂；replies 用完后抛错，便于暴露多余的调用。"""
    def _llm(_messages: list[dict[str, str]]) -> str:
        return replies.pop(0)
    return _llm


def _self_check() -> None:
    """6 例：单工具、多步衔接、越权拒绝、工具异常兜底、记忆接入、前置校验。"""

    # 1) 单工具调用，观察须是真实工具结果
    calc_agent = ToolAgent(
        role="算账员",
        goal="用工具算出准确数值",
        backstory="不允许心算，凡数值必调计算器。",
        llm=_fake([
            _block(
                """
                Thought: 需要精确乘积，心算不可靠。
                Action: calculator
                Action Input: {"expression": "128 * 46"}
                """
            ),
            _block(
                """
                Thought: 拿到 5888，可以回答。
                Final Answer: 128 × 46 = 5888。
                """
            ),
        ]),
        tools=["calculator"],
    )
    task_1 = Task(description="算一下 128 乘 46", agent=calc_agent, expected_output="一句结论")
    result_1 = ToolCrew(agents=[calc_agent], tasks=[task_1]).kickoff(inputs="128 乘 46")
    assert result_1["steps"] == ["算账员"], result_1["steps"]
    assert len(result_1["tool_calls"]) == 1, result_1["tool_calls"]
    assert result_1["tool_calls"][0]["observation"] == "5888", result_1["tool_calls"][0]
    assert "5888" in result_1["final_output"], result_1["final_output"]

    # 2) 多步工具衔接（时间 → 计算），观察按顺序回填
    multi_agent = ToolAgent(
        role="调度员",
        goal="先取时间再算耗时",
        llm=_fake([
            _block(
                """
                Thought: 先查当前时间。
                Action: get_current_time
                Action Input: {}
                """
            ),
            _block(
                """
                Thought: 已有时间，再算 3 小时的毫秒数。
                Action: calculator
                Action Input: {"expression": "3 * 3600000"}
                """
            ),
            _block(
                """
                Thought: 两步都有了。
                Final Answer: 3 小时等于 10800000 毫秒。
                """
            ),
        ]),
        tools=["calculator", "get_current_time"],
        max_steps=4,
    )
    task_2 = Task(description="查现在几点，并算 3 小时等于多少毫秒", agent=multi_agent)
    result_2 = ToolCrew(agents=[multi_agent], tasks=[task_2]).kickoff(inputs="时间与耗时")
    actions_2 = [c["action"] for c in result_2["tool_calls"]]
    assert actions_2 == ["get_current_time", "calculator"], actions_2
    assert result_2["tool_calls"][1]["observation"] == "10800000", result_2["tool_calls"][1]
    assert "10800000" in result_2["final_output"]

    # 3) 越权拒绝：只授权时间，模型却要算数，应拦截且不执行
    limited_agent = ToolAgent(
        role="值守员",
        goal="只报时间，不做计算",
        llm=_fake([
            _block(
                """
                Thought: 顺手算一下。
                Action: calculator
                Action Input: {"expression": "7 * 8"}
                """
            ),
            _block(
                """
                Thought: 越权被拒，改用授权工具查时间。
                Action: get_current_time
                Action Input: {}
                """
            ),
            _block(
                """
                Thought: 已拿到时间。
                Final Answer: 只能提供当前时间。
                """
            ),
        ]),
        tools=["get_current_time"],
    )
    task_3 = Task(description="报一下现在几点", agent=limited_agent)
    result_3 = ToolCrew(agents=[limited_agent], tasks=[task_3]).kickoff(inputs="现在几点")
    blocked_3 = result_3["blocked_calls"]
    assert len(blocked_3) == 1, f"应拦截 1 次越权，实际 {len(blocked_3)}"
    assert blocked_3[0]["action"] == "calculator", blocked_3[0]
    assert [c["action"] for c in result_3["tool_calls"]] == ["get_current_time"], "越权工具不应被真的执行"

    # 4) 工具出错由注册表兜成文本，循环继续给出结论
    fallback_agent = ToolAgent(
        role="试算员",
        goal="容错执行",
        llm=_fake([
            _block(
                """
                Thought: 试算这个表达式。
                Action: calculator
                Action Input: {"expression": "__import__('os').system('echo hi')"}
                """
            ),
            _block(
                """
                Thought: 表达式非法，改用简单算式。
                Action: calculator
                Action Input: {"expression": "2 * 3"}
                """
            ),
            _block(
                """
                Thought: 合法算式得到 6。
                Final Answer: 只算出了 2 × 3 = 6。
                """
            ),
        ]),
        tools=["calculator"],
        max_steps=3,
    )
    task_4 = Task(description="算一个可疑表达式", agent=fallback_agent)
    result_4 = ToolCrew(agents=[fallback_agent], tasks=[task_4]).kickoff(inputs="可疑表达式")
    assert "计算失败" in result_4["tool_calls"][0]["observation"], result_4["tool_calls"][0]
    assert result_4["tool_calls"][1]["observation"] == "6", "非法表达式后应能继续正常调用"
    assert "6" in result_4["final_output"]

    # 5) 记忆接入：长期召回进上下文，问答写进短期并跨轮保留
    seen: list[list[dict[str, str]]] = []

    def recording_llm(messages: list[dict[str, str]]) -> str:
        seen.append(messages)
        return _block(
            """
            Thought: 已了解。
            Final Answer: 记下了。
            """
        )

    mem_agent = ToolAgent(role="助理", goal="结合历史偏好回答", llm=recording_llm, tools=[], max_steps=2)
    mem_agent.ensure_memory().remember_fact("用户习惯晚上 8 点以后学习", tags=["偏好", "作息"])
    crew_5 = ToolCrew(agents=[mem_agent], tasks=[Task(description="我平时什么时候学习", agent=mem_agent)])
    crew_5.kickoff(inputs="学习时间")
    crew_5.kickoff(inputs="再确认一下")

    short_len = len(mem_agent.ensure_memory().short)
    assert short_len == 4, f"两轮问答应有 4 条短期记忆，实际 {short_len}"
    system_1 = next(m["content"] for m in seen[0] if m["role"] == "system")
    assert "晚上 8 点" in system_1, "长期召回应进系统提示"
    assert "本角色没有授权任何工具" in system_1, "无工具角色应明确告知不能调工具"
    assert any(m["role"] == "user" and "学习时间" in m["content"] for m in seen[1]), "上轮问答应保留在短期历史"

    # 6) 前置校验：未知工具名、max_steps=0 均应拦截
    bad_agent = ToolAgent(role="乱配", goal="x", tools=["shell_exec"])
    try:
        ToolCrew(agents=[bad_agent], tasks=[Task("试探", bad_agent)]).kickoff()
    except ValueError as exc:
        assert "不存在" in str(exc), exc
    else:
        raise AssertionError("授权未知工具应被前置校验拦截")

    zero_agent = ToolAgent(role="零步", goal="x", tools=["calculator"], max_steps=0)
    try:
        ToolCrew(agents=[zero_agent], tasks=[Task("试探", zero_agent)]).kickoff()
    except ValueError as exc:
        assert "max_steps" in str(exc), exc
    else:
        raise AssertionError("max_steps=0 应被前置校验拦截")

    print("=== Agent 接工具/记忆自测通过：授权工具 + 越权拒绝 + 异常兜底 + 记忆注入 ===")
    print(f"[1] {result_1['tool_calls'][0]['action']} -> {result_1['tool_calls'][0]['observation']}")
    print(f"[2] 工具链 {actions_2}")
    print(f"[3] 越权拦截 {blocked_3[0]['action']}；实际执行 {[c['action'] for c in result_3['tool_calls']]}")
    print(f"[4] 异常兜底 -> {result_4['tool_calls'][0]['observation'][:40]}...")
    print(f"[5] 短期记忆 {short_len} 条；长期召回已进系统提示")
    print("[6] 未知工具 / max_steps 均被拦截")


if __name__ == "__main__":
    try:
        _self_check()
    except AssertionError as exc:
        print(f"[自测失败] {exc}")
        raise
    except Exception as exc:  # 兜底：组装或调用异常给出可读提示，不裸奔堆栈
        print(f"[运行异常] {type(exc).__name__}: {exc}")
        raise
