# 2026-12-22（W8 周二）写中英文 README：项目简介、架构图、技术栈、快速开始、Demo

## 0. 今天的计划原文

W8（12/21–01/01）：项目收尾 + GitHub 发布 + 简历冲刺。今天 Windows 桌面仍不在线，原文沿用 12/20 读到的第 129–144 行：

| 日期 | 待办 |
|---|---|
| 周一 12/21 | 整理目录结构：src/ tests/ docs/ docker/；补单元测试 |
| 周二 12/22 | 写中英文 README：项目简介、架构图、技术栈、快速开始、Demo ← 本笔记 |
| 周三 12/23 | 加 MIT License、.gitignore、requirements、清理 commit |
| 周四 12/24 | 写第三篇博客《用 Cursor 从零开发多智能体销售系统》 |
| 周五 12/25 | 简历项目栏撰写（对照 JD 逐条映射） |
| 周六 12/26 | 准备面试话术：为何选 LangGraph？MCP vs 传统 function call？RAG 如何优化召回？ |
| 周日 12/27 | 正式将项目设为 Public、投出实习申请（含旺小宝同类岗位） |

## 1. 今日学习要点

- **README 是给「陌生人 + 面试官」看的 30 秒说明书。** 顺序按读者关心的问题排：这是什么（简介）→ 长什么样（架构图）→ 用什么做的（技术栈）→ 怎么跑起来（快速开始）→ 跑出来什么样（Demo）→ 做到哪了、边界在哪（进度 / 已知边界）。原来的 README 是按周记流水账，第一次看的人找不到入口。
- **好的架构图讲「分层 + 依赖方向」，不是文件清单。** 把 26 个模块归进四层：接入层（`agent_api.py`、命令行入口）→ 编排层（LangGraph 三个工作流）→ 能力层（RAG 底座、GraphRAG、工具/ReAct、记忆、MCP、多智能体）→ 基础设施层（`chat_with_llm`、`observability`、`token_cost`、存储）。模块之间尽量互不依赖、可单独替换；`agent_api.py` 是唯一对外入口，自测直接跑脚本。
- **图用 Mermaid 写进 Markdown。** GitHub 原生渲染，跟代码一起 diff、一起评审，不会像 PNG 那样过期没人改。`mmdc`（mermaid-cli）可以离线把块渲染成 SVG/PNG 做校验：今天 6 个 mermaid 块（中英各 3 个）全部渲染通过，并肉眼看了中文架构图排版正常。
- **技术栈表要写「实测版本」而不是抄 requirements 的区间。** `requirements.txt` 写的是 `langgraph>=1.2`、`pytest>=8`，表里括号注明本机实测 `langgraph 1.2.24`、`pytest 9.2.0`、`fastapi 0.168.3`、`uvicorn 0.55.0`、`pydantic 2.14.4`、`mcp 2.3.0`、`pypdf 7.3.1`、Python 3.12.11，两者口径分开：约束看 requirements，事实看实测。
- **Demo 段必须来自真实运行输出，并写清「没录什么」。** 摘录了 5 段真实 stdout：pytest 72 passed、GraphRAG `--compare` 对照、`rag_retriever` 三段兜底/增量/重试、`langgraph_rag_service` 未命中/检索异常兜底、`agent_api` 离线自测 + `--serve` 后 `/health` 200。耗时和 trace_id 每次运行都会变，所以在 Demo 开头注明「为某次运行的原样摘录」。同时如实写了没录 Demo 视频/GIF、没有前端页面、真实密钥的 `POST /chat` 未拿到响应。
- **中英双语的取舍。** 英文版不是逐字直译中文长文，而是同源事实的精简版（英文读者更关心 Introduction / Architecture / Tech Stack / Quick Start / Demo / Limitations），并保留中文原样输出与中文知识库提问以保持可复现；顶部互相放 `中文 | English` 切换。
- **README 是文档不是宣传页。** 已知边界、W7 顺延 0/3、技术债 #4 #6 #8、compose 未实跑这些不好看的事实全部保留在英文版 Known limitations 里，不隐藏。

## 2. 今天交付了什么

| 位置 | 变更 |
|---|---|
| `README.md` | 顶部加 `中文 \| English` 切换；新增「项目简介」「系统架构图」（四层 Mermaid 图 + 4 条分层说明）、「技术栈」（11 行表）、「Demo」（5 段真实输出摘录 + 未包含项）；「运行方式」改名「快速开始」并补准备条件；W8 进度补 12/22 条目；已知边界补 2026-12-22 云主机实测记录 |
| `README_EN.md`（新增） | 英文版：Introduction / Repository layout / Architecture（含 W5 客服流程、W6 RAG 流程两张英文 Mermaid 图）/ Tech stack / Quick start / Demo / Progress / Known limitations |
| `notes/2026-12-22_bilingual-readme.md`（新增） | 本笔记 |

本日未改任何代码与测试。**推送方式**：云主机仍无 `git push` 凭据，用 GitHub OAuth 连接器的 `push_files` 整文件推送 `README.md`、`README_EN.md`、本笔记三个文件，推完 `git fetch` 并逐文件 `diff` 校验与本地一致。

## 3. 验证（云主机 `/home/user/.venv-langgraph/bin/python`，全部离线）

- 文档改动后回归：`python -m pytest tests -q` → **72 passed**；19 个脚本自测 + `graphrag_min_demo.py --compare` 全部 exit 0（文档改动不影响代码，复跑确认）。
- Mermaid 校验：`mmdc -i <块>.mmd -o <块>.svg -p pptr.json`（chromium 无头）→ 6 个块（`README.md` 3 个：架构图 / W5 客服流程 / W6 RAG 流程；`README_EN.md` 3 个）全部渲染成功，SVG 大小 42–124 KB；中文架构图另渲染 PNG 肉眼检查，四层分区与连线正常，无语法报错。
- Demo 摘录核对：把 `agent_api.py`、`rag_retriever.py`、`langgraph_rag_service.py`、`graphrag_min_demo.py --compare` 的 stdout 与 README Demo 段逐行对照，文字一致；耗时 / trace_id 已在 Demo 注明随运行变化。
- 远端一致性：`push_files` 后 `git fetch origin`，`git show origin/main:<path>` 与本地 `README.md`、`README_EN.md`、`notes/2026-12-22_bilingual-readme.md` 逐字节 `diff` 一致；`git reset --hard origin/main` 后工作区干净。

## 4. 没验证 / 没做的（如实）

- **没录 Demo 视频 / GIF**：原文 W7 检查点有此项、W8 周日检查点要求 README 带 Demo；今天只放了文字输出摘录，没有录屏。计划周日 12/27 才投实习，Demo GIF 是否补录待定（需要桌面环境）。
- **真实密钥 `POST /chat` 未跑通**：今天在云主机 `python src/agent_api.py --serve` 后，`GET /health` 返回 200（带 `x-trace-id`），但 `POST /chat`（消息「USB 扩展坞掉盘怎么办」，走真实 `chat_with_llm` 路径）60 秒内未返回响应，客户端超时；云主机 `.env` 里的 `DASHSCOPE_API_KEY` 是否有效、出网是否可达都没查，原因未排查，已在 README「已知边界」与 Demo「未包含」里写明。
- **`docker compose up` 仍未实跑**：两环境均无 Docker 引擎，技术栈表里部署行标注「尚未实跑 compose」。
- **架构图里没有 A2A、前端、真实 A2A 委派等未实现模块**：图只画仓库里真实存在的模块；W7 顺延的 A2A 委派、前端页面、SSE 流式未出现在图中。
- **英文版较早的 notes / blog 仍是中文**：`notes/` 与 `blog/` 未翻译，英文 README 的 Progress 里已说明 notes 为中文。

## 5. 留给后面

- 周三 12/23：加 MIT License、核查 `.gitignore` / `requirements.txt`（两者已存在，重点在补 LICENSE 与清理 commit——12/12 的 4 个试错提交是否改写历史待用户拍板）。
- 周四 12/24：第三篇博客《用 Cursor 从零开发多智能体销售系统》。
- 周日 12/27 检查点对照：GitHub 项目 Public（匿名 API 显示当前已是 public，但按计划周日再确认）、README/Demo/架构图/License 齐全、3 篇博客链接挂进 README、简历每条要求有证明。
