"""crew_review_rework.py — CrewAI 风格评审返工回路（第 6 周周二产物）。

承接周一 ``crew_min_crew.py`` 的 sequential 最小编组，在生产链之后加一个评审角色：

- 生产链按 sequential 依次产出成稿（复用周一的 Agent / Task 抽象与上下文传递）；
- Reviewer 审阅成稿，给出 ``APPROVED``（通过）或 ``REWORK``（需修改 + 意见）；
- 未通过且未达返工上限时，把「上一版成稿 + 评审意见」打回末位生产任务重写，再评审；
- 达到返工上限仍未通过，以最后一版交付，并在结果里标注未通过，不强行赶进度。

评审协议（文本约定，离线可断言，不强制 JSON）：

- 评审回复以 ``APPROVED`` 开头：通过，后接点评；
- 以 ``REWORK`` 开头：需返工，后接修改意见；
- 无法识别格式时兜底放行（避免死循环），并在备注里标注。

设计约定（沿用本仓库既有风格）：

- LLM 依赖可注入：Agent / Reviewer 的 ``llm`` 传 None 时走默认 ``chat_completion``；
  自测全程注入假调用器，不发起真实 HTTP、不读取密钥。
- 异常文本兜底：生产角色或评审角色调用抛错时转可读话术，不中断整条链路。
- 默认 LLM 在调用时才懒加载，import 本模块不读 ``.env``。

离线自测：``python crew_review_rework.py``。

演进记录：
  - 周一：Agent / Task / Crew / sequential Process 最小编组（见 crew_min_crew.py）。
  - 周二：生产链 + Reviewer 评审 + 打回末位任务重写 + 返工上限保护。

后续任务分工（本周排期，不在今天实现）：
  - Agent 接既有工具注册表与记忆模块；
  - RAG：知识库切块、embedding 检索、检索结果进生成上下文；
  - hierarchical（主管分派）编排留后续评估。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from crew_min_crew import Agent, Task, LlmFn, _build_messages, _default_llm


# ---------------------------------------------------------------------------
# 评审结论解析
# ---------------------------------------------------------------------------
def _parse_review(reply: str) -> tuple[bool, str]:
    """把评审回复解析成 ``(是否通过, 点评/意见)``。

    无法识别协议格式时兜底放行，避免评审格式问题触发无限返工；备注里标注原因。
    """
    text = (reply or "").strip()
    upper = text.upper()
    if upper.startswith("APPROVED"):
        return True, text[len("APPROVED"):].strip(" ：:")
    if upper.startswith("REWORK"):
        return False, text[len("REWORK"):].strip(" ：:")
    return True, "评审结论格式无法识别，按通过处理。"


# ---------------------------------------------------------------------------
# 消息组装：返工消息 / 评审消息
# ---------------------------------------------------------------------------
def _build_rework_messages(
    task: Task,
    inputs: str,
    upstream: list[str],
    last_output: str,
    review_note: str,
) -> list[dict[str, str]]:
    """返工轮消息：角色设定 + 任务 + 上游要点 + 上一版成稿 + 评审修改意见。"""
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
    user_parts.append(f"上一版成稿：{last_output}")
    user_parts.append(f"评审意见（请据此修改，不要引入未在材料中出现的新事实）：{review_note}")

    return [
        {"role": "system", "content": " ".join(system_parts)},
        {"role": "user", "content": "\n".join(user_parts)},
    ]


def _build_review_messages(
    reviewer: Agent,
    inputs: str,
    draft: str,
    upstream: list[str],
) -> list[dict[str, str]]:
    """评审消息：评审角色设定 + 原始输入 + 上游要点 + 待评审成稿 + 回复格式约定。"""
    system_parts = [f"你是{reviewer.role}。"]
    if reviewer.goal:
        system_parts.append(f"目标：{reviewer.goal}。")
    if reviewer.backstory:
        system_parts.append(f"背景：{reviewer.backstory}。")

    user_parts = ["请审阅下面的成稿是否达成目标、依据是否充分、表述是否清楚。"]
    if inputs.strip():
        user_parts.append(f"原始输入：{inputs.strip()}")
    if upstream:
        user_parts.append("上游产出要点：\n" + "\n".join(f"- {item}" for item in upstream))
    user_parts.append(f"待评审成稿：{draft}")
    user_parts.append("回复格式：通过以 APPROVED 开头并附点评；需修改以 REWORK 开头并写明具体意见。")

    return [
        {"role": "system", "content": " ".join(system_parts)},
        {"role": "user", "content": "\n".join(user_parts)},
    ]


# ---------------------------------------------------------------------------
# 评审编组：生产链 + 评审回路
# ---------------------------------------------------------------------------
@dataclass
class ReviewCrew:
    """带评审返工回路的编组。

    属性:
        agents: 编组内注册的全部 Agent（含生产角色与评审角色）。
        tasks: 生产链任务列表，按 sequential 执行。
        reviewer: 评审角色 Agent，必须已在 ``agents`` 中注册。
        max_reworks: 最多返工次数；0 表示只评审一次、不返工。
    """

    agents: list[Agent]
    tasks: list[Task]
    reviewer: Agent
    max_reworks: int = 1

    def _validate(self) -> None:
        """前置校验：评审者已注册；生产链非空；返工次数非负；任务绑定 Agent 已注册。"""
        registered = {a.role for a in self.agents}
        if self.reviewer.role not in registered:
            raise ValueError(f"评审者 {self.reviewer.role!r} 不在编组注册列表中")
        if not self.tasks:
            raise ValueError("生产链任务列表不能为空")
        if self.max_reworks < 0:
            raise ValueError(f"max_reworks 不能为负，收到：{self.max_reworks}")
        for task in self.tasks:
            if task.agent.role not in registered:
                raise ValueError(f"任务绑定的 Agent {task.agent.role!r} 不在编组注册列表中")

    def _invoke(self, agent: Agent, messages: list[dict[str, str]]) -> str:
        """调用角色 LLM；异常转可读兜底话术，不中断整条链路。"""
        llm = agent.llm or _default_llm
        try:
            return llm(messages)
        except Exception as exc:  # noqa: BLE001 - 单角色异常不打断协作链
            return f"【{agent.role} 暂时不可用】{type(exc).__name__}: {exc}，本轮产出缺失。"

    def kickoff(self, inputs: str = "") -> dict[str, Any]:
        """跑生产链 → 评审 → 必要时打回末位任务重写，直到通过或达返工上限。

        Returns:
            {
                "final_output": 最后一版成稿文本,
                "approved": 最终是否通过评审,
                "rework_count": 实际返工次数,
                "steps": 依次执行的角色名列表（含返工轮次的重跑角色）,
                "review_history": 每轮评审记录 [{round, approved, note, draft}],
                "task_outputs": 生产链各任务最终产出 [{role, output}],
            }
        """
        self._validate()

        upstream: list[str] = []
        steps: list[str] = []
        task_outputs: list[dict[str, str]] = []

        # 1) 首轮生产链：sequential，上游产出追加为下游上下文。
        for task in self.tasks:
            messages = _build_messages(task, inputs, upstream)
            reply = self._invoke(task.agent, messages)
            task.output = reply
            steps.append(task.agent.role)
            task_outputs.append({"role": task.agent.role, "output": reply})
            upstream.append(reply)

        draft = self.tasks[-1].output
        review_history: list[dict[str, Any]] = []
        rework_count = 0
        approved = False

        # 2) 评审 + 返工回路：最多评审 max_reworks + 1 轮（首轮 + 各返工轮）。
        for round_no in range(self.max_reworks + 1):
            review_messages = _build_review_messages(
                self.reviewer, inputs, draft, upstream[:-1]
            )
            review_reply = self._invoke(self.reviewer, review_messages)

            if "暂时不可用" in review_reply:
                # 评审角色异常：兜底放行，避免评审服务故障阻断交付；备注保留异常说明。
                approved, note = True, review_reply
            else:
                approved, note = _parse_review(review_reply)

            review_history.append(
                {"round": round_no + 1, "approved": approved, "note": note, "draft": draft}
            )
            steps.append(self.reviewer.role)
            if approved:
                break
            if rework_count >= self.max_reworks:
                break

            # 3) 打回末位生产任务，带上一版成稿与评审意见重写。
            rework_count += 1
            last_task = self.tasks[-1]
            rework_messages = _build_rework_messages(
                last_task, inputs, upstream[:-1], draft, note
            )
            revised = self._invoke(last_task.agent, rework_messages)
            last_task.output = revised
            draft = revised
            steps.append(last_task.agent.role)
            task_outputs[-1] = {"role": last_task.agent.role, "output": revised}
            upstream[-1] = revised

        return {
            "final_output": draft,
            "approved": approved,
            "rework_count": rework_count,
            "steps": steps,
            "review_history": review_history,
            "task_outputs": task_outputs,
        }


# ---------------------------------------------------------------------------
# 离线自测
# ---------------------------------------------------------------------------
def _self_check() -> None:
    """断言一次通过、返工后通过、达上限交付、评审异常兜底、前置校验。"""

    calls: list[dict[str, Any]] = []

    def fake_llm(
        role: str,
        replies: list[str],
        sink: Optional[list[dict[str, Any]]] = None,
    ) -> LlmFn:
        """按调用顺序返回预设回复；超出后重复最后一条。记录每次消息便于断言。"""
        record = sink if sink is not None else calls
        state = {"i": 0}

        def _llm(messages: list[dict[str, str]]) -> str:
            record.append({"role": role, "messages": messages})
            text = replies[min(state["i"], len(replies) - 1)]
            state["i"] += 1
            return text

        return _llm

    # 1) 一次通过：研究员 → 撰稿人 → 评审 APPROVED，不返工。
    researcher = Agent(
        role="研究员",
        goal="提炼事实要点",
        llm=fake_llm("研究员", ["事实要点：成本低、可离线自测、依赖可控。"]),
    )
    writer_reply = "成稿：建议先以轻量骨架跑通协作，再按需引入重框架。"
    writer = Agent(
        role="撰稿人",
        goal="整理成稿",
        llm=fake_llm("撰稿人", [writer_reply]),
    )
    reviewer = Agent(
        role="评审",
        goal="审阅成稿是否达标",
        llm=fake_llm("评审", ["APPROVED 要点齐全，结论明确。"]),
    )
    research_task = Task("提炼要点", researcher, expected_output="要点列表")
    write_task = Task("撰写成稿", writer, expected_output="一段成稿")
    crew = ReviewCrew(
        agents=[researcher, writer, reviewer],
        tasks=[research_task, write_task],
        reviewer=reviewer,
    )
    result = crew.kickoff(inputs="多智能体评审回路")

    assert result["approved"] is True, "首轮评审应通过"
    assert result["rework_count"] == 0, "不应发生返工"
    assert result["steps"] == ["研究员", "撰稿人", "评审"], f"执行顺序不符：{result['steps']}"
    assert result["final_output"] == writer_reply, "最终产出应为撰稿人成稿"
    assert write_task.output == writer_reply, "撰稿人任务产出未回填"
    assert result["review_history"][0]["approved"] is True, "首轮评审记录应为通过"

    # 2) 先返工后通过：首轮 REWORK，撰稿人按意见改写，第二轮 APPROVED。
    calls_v: list[dict[str, Any]] = []
    writer_v = Agent(
        role="撰稿人",
        goal="整理成稿",
        llm=fake_llm("撰稿人", [
            "成稿 v1：先跑通协作。",
            "成稿 v2：先跑通协作；补充成本低、依赖可控。",
        ], sink=calls_v),
    )
    reviewer_v = Agent(
        role="评审",
        goal="审阅成稿",
        llm=fake_llm("评审", [
            "REWORK 缺少成本与依赖结论，请补上。",
            "APPROVED 已补充成本与依赖结论。",
        ], sink=calls_v),
    )
    crew_v = ReviewCrew(
        agents=[researcher, writer_v, reviewer_v],
        tasks=[Task("提炼要点", researcher), Task("撰写成稿", writer_v)],
        reviewer=reviewer_v,
        max_reworks=1,
    )
    result_v = crew_v.kickoff(inputs="多智能体评审回路")

    assert result_v["approved"] is True, "返工后应通过"
    assert result_v["rework_count"] == 1, "应返工一次"
    assert result_v["final_output"] == "成稿 v2：先跑通协作；补充成本低、依赖可控。"
    assert result_v["steps"] == ["研究员", "撰稿人", "评审", "撰稿人", "评审"], (
        f"返工轮次顺序不符：{result_v['steps']}"
    )

    # 返工轮撰稿人必须看到上一版成稿与评审意见。
    writer_calls = [c for c in calls_v if c["role"] == "撰稿人"]
    assert len(writer_calls) == 2, "撰稿人应有首轮与返工两次调用"
    rework_user = "\n".join(m["content"] for m in writer_calls[1]["messages"] if m["role"] == "user")
    assert "成稿 v1：先跑通协作。" in rework_user, "返工消息未带上一版成稿"
    assert "成本与依赖结论" in rework_user, "返工消息未带评审意见"

    # 3) 达上限仍未通过：以最后一版交付，标注未通过，不崩溃。
    reviewer_stub = Agent(
        role="评审",
        goal="审阅成稿",
        llm=fake_llm("评审", ["REWORK 仍不达标。", "REWORK 还是不达标。"]),
    )
    crew_stuck = ReviewCrew(
        agents=[researcher, writer, reviewer_stub],
        tasks=[Task("提炼要点", researcher), Task("撰写成稿", writer)],
        reviewer=reviewer_stub,
        max_reworks=1,
    )
    result_stuck = crew_stuck.kickoff(inputs="测试达上限")

    assert result_stuck["approved"] is False, "达上限仍不达标应标注未通过"
    assert result_stuck["rework_count"] == 1, "返工次数应等于上限"
    assert len(result_stuck["review_history"]) == 2, "应保留两轮评审记录"
    assert result_stuck["final_output"] == writer_reply, "应交付最后一版成稿"

    # 4) 评审角色异常：兜底放行，备注保留异常说明，不阻断交付。
    def broken_reviewer(_messages: list[dict[str, str]]) -> str:
        raise RuntimeError("评审服务连接断开")

    reviewer_broken = Agent(role="评审", goal="审阅", llm=broken_reviewer)
    crew_broken = ReviewCrew(
        agents=[researcher, writer, reviewer_broken],
        tasks=[Task("提炼要点", researcher), Task("撰写成稿", writer)],
        reviewer=reviewer_broken,
    )
    result_broken = crew_broken.kickoff(inputs="测试评审异常")

    assert result_broken["approved"] is True, "评审异常应兜底放行"
    assert "暂时不可用" in result_broken["review_history"][0]["note"], "备注未保留异常说明"
    assert result_broken["rework_count"] == 0, "评审异常不应触发返工"

    # 5) 前置校验：评审者未注册 / 返工次数为负，应抛 ValueError。
    outsider_reviewer = Agent(role="外来评审", goal="不在编组内")
    bad_review = ReviewCrew(
        agents=[researcher, writer],
        tasks=[Task("提炼要点", researcher), Task("撰写成稿", writer)],
        reviewer=outsider_reviewer,
    )
    try:
        bad_review.kickoff()
    except ValueError:
        pass
    else:
        raise AssertionError("未注册评审者应当被前置校验拦截")

    bad_limit = ReviewCrew(
        agents=[researcher, writer, reviewer],
        tasks=[Task("提炼要点", researcher), Task("撰写成稿", writer)],
        reviewer=reviewer,
        max_reworks=-1,
    )
    try:
        bad_limit.kickoff()
    except ValueError:
        pass
    else:
        raise AssertionError("max_reworks 为负应当被前置校验拦截")

    print("=== 评审返工回路自测通过：一次通过 / 返工后通过 / 达上限交付 / 评审异常兜底 / 校验 ===")
    print(f"原始输入: 多智能体评审回路")
    print(f"执行链路: {' -> '.join(result['steps'])}")
    for item in result["task_outputs"]:
        print(f"[{item['role']}] {item['output']}")
    print(f"评审结论: {'通过' if result['approved'] else '未通过'}；返工 {result['rework_count']} 次")
    for record in result["review_history"]:
        print(f"  第{record['round']}轮评审: {'通过' if record['approved'] else '返工'} — {record['note']}")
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
