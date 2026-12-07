# W6 周一：CrewAI 核心概念 + 最小多智能体协作骨架

> 日期：2026-12-07（周一）｜阶段：第 6 周 CrewAI 多智能体 + RAG 系统
> 产物：`crew_min_crew.py`（离线自测通过；LLM 注入假实现，未发起真实 HTTP、未读密钥）

## 〇、口径说明（限制）

计划文档存于 Windows 本地，本轮触发时桌面离线、云主机不可达，**W6 周一的细分条目未能逐条核对**。按本周主题「CrewAI 多智能体 + RAG」与既往周一口径（概念入门 + 最小骨架跑通）落地；RAG（知识库切块 / embedding 检索）安排在周中后段，今天不做。若后续能打开计划文档，需对齐原文再微调。

## 一、今天解决什么

单 Agent 是一个大脑从头做到尾；多智能体把任务拆给**角色分工**的多个 Agent，按流程协作产出。今天对齐 CrewAI 的四个核心抽象，用轻量骨架先把「研究员 → 撰稿人」顺序协作跑通：

- **Agent**：有角色定位的执行者（role / goal / backstory / 可替换 LLM）。
- **Task**：分配给某 Agent 的一项工作（description / expected_output），执行后回填 output。
- **Crew**：一组 Agent + 一组 Task 的编组。
- **Process**：编排方式；今天只实现 `sequential`（顺序执行，上游产出作下游上下文）。

## 二、抽象映射（本骨架 ↔ CrewAI）

| CrewAI 概念 | 本骨架实现 | 说明 |
|---|---|---|
| Agent | `Agent` dataclass | `role` / `goal` / `backstory` / `llm`（可注入） |
| Task | `Task` dataclass | `description` / `agent` / `expected_output` / `output` 回填 |
| Crew | `Crew` dataclass | 持有 `agents`、`tasks`、`process` |
| Process（sequential） | `Crew.kickoff()` 顺序遍历 | 上游 task.output 追加进下游 messages |
| Process（hierarchical） | 未实现 | 主管 Agent 分派 / 评审回路留后续 |

## 三、核心做法

### 1. 消息组装：角色设定 + 任务 + 上游上下文

```python
def _build_messages(task, inputs, upstream):
    system = f"你是{role}。目标：{goal}。背景：{backstory}。期望产出：{expected_output}。"
    user = ["任务：...", "原始输入：...", "上游已完成的产出：- ..."]
    return [{"role": "system", ...}, {"role": "user", ...}]
```

- 系统消息写角色定位与产出约束；用户消息带任务、原始输入、已完成任务的产出列表；
- 下游能看到上游成果，这是顺序协作能衔接的关键。

### 2. sequential 执行 + 单角色异常兜底

```python
for task in self.tasks:
    messages = _build_messages(task, inputs, upstream)
    try:
        reply = (task.agent.llm or _default_llm)(messages)
    except Exception as exc:
        reply = f"【{role} 暂时不可用】{type(exc).__name__}: {exc}，本轮产出缺失。"
    task.output = reply
    upstream.append(reply)
```

- 沿用 `tools.execute_tool` / `_safe_invoke` 的「异常转文本、不中断链路」思路；
- 某个角色挂掉，下游仍能拿到「上游资料缺失」的兜底上下文继续成文。

### 3. 前置校验

- `process` 只允许 `sequential`，其余抛 `ValueError`；
- 任务绑定的 Agent 必须在编组 `agents` 列表内注册，否则抛 `ValueError`，避免悬空引用。

### 4. LLM 依赖可注入、懒加载

- `Agent.llm` 传 None 时用默认 `chat_with_llm.chat_completion`；
- 默认 LLM 在 `kickoff` 调用时才 `import chat_with_llm`，import 本模块不读 `.env`；自测全程注入假调用器。

## 四、离线自测结论（`python crew_min_crew.py`）

| # | 用例 | 断言 | 结果 |
|---|---|---|---|
| 1 | 研究员 → 撰稿人顺序协作 | `steps == [研究员, 撰稿人]`；撰稿人消息含研究员产出；最终产出 = 末位任务结果 | 通过 |
| 2 | 调研员 LLM 抛 `RuntimeError` | 回「暂时不可用」兜底话术；链路仍走到撰稿人并成文 | 通过 |
| 3 | 任务绑定未注册 Agent | 前置校验抛 `ValueError` | 通过 |

`py_compile` 通过；脚本无第三方重依赖 import、无密钥字面量，`.env` 不入库。

## 五、边界与遗留

- **未安装官方 `crewai`**：dry-run 显示其依赖约 80 个包（openai、qdrant-client、lancedb、pyarrow、opentelemetry、pdfplumber、tokenizers 等），且会升级既有 `mcp` / `httpx`；运行时还强制绑定 LLM，离线桩模型不易注入。周一先以自研骨架吃透概念，是否引入官方框架后续再按需要评估。
- **只有 sequential**：hierarchical（主管分派）、角色间评审 / 返工回路未实现。
- **未接工具与记忆**：Agent 暂不可调用既有 `tools` 注册表，也未接 `memory` 模块。
- **RAG 未开始**：知识库切块、embedding 稠密向量、向量库检索留本周后段；当前长期记忆仍是 `memory.py` 的词袋 Jaccard 粗召回。
- **真实 LLM 端到端未验证**：默认路径代码已接通，未在有网环境跑真实模型。

## 六、本周后续预告

- 多智能体复用既有工具 / 记忆；评审与返工回路；
- RAG：知识库切块 → embedding 检索 → 检索片段进生成上下文；
- 进场后续做前先核对本地 / 远程对齐到最新 `main`。

## 七、一句话复盘

多智能体的本质是「把一个大脑的职责拆成多个带角色的执行者，用流程规定谁先谁后、成果怎么传」；先在轻量骨架上把抽象和数据流跑通，再决定要不要背上重框架依赖。
