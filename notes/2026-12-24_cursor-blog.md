# 2026-12-24（W8 周四）写第三篇博客《用 Cursor 从零开发多智能体销售系统》+ 博客链接挂进 README

## 0. 今天的计划原文

Windows 桌面恢复在线，今天直接读到计划原文（`C:\Users\Ma\Desktop\机器人\制定八周学习计划_2026-11-07_20-15.md` 第 129–144 行），与 12/20 记下的 W8 段落一致：

| 日期 | 待办 |
|---|---|
| 周一 12/21 | 整理目录结构：src/ tests/ docs/ docker/；补单元测试 |
| 周二 12/22 | 写中英文 README：项目简介、架构图、技术栈、快速开始、Demo |
| 周三 12/23 | 加 MIT License、.gitignore、requirements、清理 commit |
| 周四 12/24 | 写第三篇博客《用 Cursor 从零开发多智能体销售系统》← 本笔记 |
| 周五 12/25 | 简历项目栏撰写（对照 JD 逐条映射） |
| 周六 12/26 | 准备面试话术：为何选 LangGraph？MCP vs 传统 function call？RAG 如何优化召回？ |
| 周日 12/27 | 正式将项目设为 Public、投出实习申请（含旺小宝同类岗位） |

W8 检查点（1/1 前）：GitHub 项目 Public 发布，README/Demo/架构图/License 齐全 / 3 篇技术博客链接挂进 README / 简历完成，每条招聘要求都有对应证明。

## 1. 今日学习要点

- **写技术博客的第一原则是「不编」。** 今天的标题是计划定的《用 Cursor 从零开发多智能体销售系统》，但两个事实对不上标题：① 本机没装过 Cursor（`notes/2026-11-09_cursor-modes-refactor.md` 原话「你电脑上目前没装 Cursor」）；② 仓库里没有一个 CRM 式「销售系统」成品，真实落地的是通用组件（LLM 调用层、工具注册表、MCP 订单库、LangGraph 客服流、CrewAI 风格多智能体三件套、RAG），三件套的示例角色是「研究员 → 撰稿人 → 评审」。处理方式：标题沿用计划原文，在文首引用块和第十节「边界」里写明这两点——Cursor 部分写成按官方三模式（Chat / Composer / Agent）的操作路线与提示词模板，销售场景写成已有组件的映射表（已实现 / 仅设计映射 / 没做 三列），不把映射写成已实现。
- **Cursor 三模式怎么分工**（来自 11/09 笔记）：Chat = 问答、解释代码；Composer = 跨文件一次生成 / 修改（第 2 周把 LLM 调用从 `weather_assistant.py` 抽到 `chat_with_llm.py`，文件 35086 → 32434 字节，净减约 2.6KB 重复代码）；Agent = 给目标自己读文件、跑命令、看报错再改。
- **给 AI 写代码的提示词要带「验收命令」。** 有效模板三件套：输入输出契约 + 沿用仓库既有风格（dataclass / LLM 可注入 / 异常文本兜底 / import 不读 .env）+ 验收命令（`python src/xxx.py` 退出码 0，列出要覆盖的分支）。先把验收写清，再动手。
- **什么时候才拆多 Agent：** 单 Agent + 工具 + LangGraph 状态图能覆盖「查单 / 推荐 / 闲聊 / 下单确认」时不需要拆；出现「产出要被另一个角色审核打回」「不同角色的工具权限与记忆要隔离」才值得拆。仓库里对应的就是 `crew_min_crew`（Agent/Task/Crew + sequential）、`crew_review_rework`（APPROVED / REWORK + 返工上限）、`crew_agent_tooluse`（`ToolAgent.tools` 白名单 + `AgentMemory`）。
- **博客里引用的每个数字都要能对回代码或自测输出：** 256 维离线哈希向量、`max_batch=10`、`top_k=6 → top_n=3`、`alpha=0.6`、`min_score=0.15`、`max_chars=600`、`max_reworks=1`、`DEFAULT_MAX_STEPS=5`、`DEFAULT_JSON_RETRIES=3`、`CHUNKER_VERSION='section-v2'`、`pytest 72 例`——全部来自 `src/` 常量或今天复跑的输出，没有估的数。

## 2. 今天交付了什么

| 位置 | 变更 |
|---|---|
| `blog/2026-12-24_cursor-multi-agent-sales-system.md` | **新增**（305 行）。第 8 周产物，计划口径第 3 篇发布稿、仓库内第 4 篇草稿。十节：① 哪些活值得拆多 Agent + 销售角色映射表 ② Cursor 三模式分工 + 提示词模板 ③ LLM 调用层 ④ 工具与 ReAct ⑤ MCP 订单库 ⑥ LangGraph 客服流 ⑦ 多智能体三件套 ⑧ RAG 与 GraphRAG 对照 ⑨ 踩坑汇总表 ⑩ 边界（如实说明）+ 附录文件清单。文首引用块先声明「未装 Cursor / 无 CRM 成品」。 |
| `README.md` | 新增「技术博客（草稿，尚未发布到平台）」小节，4 篇草稿相对链接挂上；阶段进度 W8 行加 `blog/`（第 4 篇草稿）；W8 进度补 12/24 四条；新增「W8 检查点对照（截至 2026-12-24）」小节。 |
| `README_EN.md` | 同步：新增 "Technical blog (drafts, not yet published)" 小节（4 篇链接）、W8 行加 `blog/`（4th draft）、Progress 补 2026-12-24 条目、notes 记录范围改到 2026-12-24。 |
| `notes/2026-12-24_cursor-blog.md` | 本笔记。 |

未改任何代码与测试。

## 3. 博客内容与仓库证据对照

| 博客里的说法 | 来源 |
|---|---|
| 工具只有 `calculator` / `get_current_time`，未知工具返回可用列表 | `src/tools.py` `TOOL_REGISTRY`、自测输出 |
| ReAct 文本协议 + `max_steps=5` + 假 LLM 注入 | `src/min_agent.py` 文件头与 `DEFAULT_MAX_STEPS` |
| `SO-20261101 是张伟的机械键盘 K87，¥329.00，状态已完成` | `src/mcp_db_tool.py` 自测末行（今天复跑原样） |
| 四类意图 + `interrupt()` + 非批准一律拒绝 + `_safe_invoke` | `src/langgraph_customer_service.py` 文件头、`route_confirm`、`confirm_node` |
| `crew_min_crew` 输出三段（研究员 / 撰稿人 / 成稿） | `src/crew_min_crew.py` 自测末行（今天复跑原样） |
| `ReviewCrew(max_reworks=1)`、APPROVED / REWORK、格式无法识别兜底放行 | `src/crew_review_rework.py` `_parse_review`、`ReviewCrew` |
| 越权拦截 calculator；`[1] calculator -> 5888` | `src/crew_agent_tooluse.py` 自测末行（今天复跑原样） |
| `section-v2` 分节切块、`CHUNKER_VERSION`、`min_score=0.15`、`max_batch=10` | `src/rag_retriever.py`、`src/langgraph_rag_service.py` `RagDeps` |
| 三篇旧博客第 3 篇标「计划口径第 2 篇发布稿，仓库内第 3 篇」 | `blog/2026-12-13_rag-customer-service-agent.md` 第 3 行 |

## 4. 验证

- 文档链接：`README.md` / `README_EN.md` 中 4 条 `blog/...` 相对链接逐个 `[ -f ]` 检查，全部存在（中英各 4 条，无 MISSING）。
- 文件结尾换行：新博客、`README.md`、`README_EN.md` 末字节均为 `0a`。
- 回归：`python -m pytest tests -q` → **72 passed**（3.41s）；18 个离线自测脚本（agent_api、observability、rag_retriever、langgraph_rag_service、langgraph_customer_service、crew_min_crew、crew_review_rework、crew_agent_tooluse、tools、memory、min_agent、langgraph_intent_routing、langgraph_min_graph、mcp_hello_server、mcp_order_server、mcp_knowledge_server、mcp_client、mcp_db_tool）全部 exit 0；`graphrag_min_demo.py --compare` exit 0（`skipped []`）。
- 顺带观察（未深究）：`token_cost.py` 不是离线自测脚本，直接运行会真实调用 `maas.qianwenaiapi.com` 并抛 `401 Client Error: Unauthorized`——说明云主机出网可达，但 `.env` 里的 key 或接口地址没被接受；这与 12/22 云主机 `POST /chat` 60 秒无响应的关系未排查，只记事实。

## 5. 没验证 / 没做的

- **4 篇博客均未发布到任何平台**（掘金 / 知乎需本人账号操作）；今天只是写草稿 + 挂 README 链接。
- **没有用 Cursor 实际跑一遍文中的提示词**（本机未装 Cursor）；提示词是按仓库已有代码与文件头约束反写的。
- 博客里的代码片段是节选 / 改写排版，不是逐字全文；完整代码以 `src/` 为准。
- W8 检查点当前状态：Public 与 README/Demo/架构图/License —— `[~]`（Demo 无录屏 / GIF，仓库匿名 API 显示已是 public，周日再确认）；博客链接挂 README —— `[~]`（已挂仓库草稿，未发布平台）；简历 —— `[ ]` 未做。

## 6. 留给后面

- 周五 12/25：简历项目栏（对照 JD 逐条映射）。
- 周六 12/26：面试话术三题（为何选 LangGraph / MCP vs 传统 function call / RAG 如何优化召回）。
- 周日 12/27：确认项目 Public、投实习申请（含旺小宝同类岗位）、对照 W8 检查点做最终核对。
- 可选（需本人操作）：把 `blog/` 草稿发布到掘金 / 知乎后，把 README 里的相对链接换成或补上平台链接；Windows 本地 `E:\VSagent\DY` 桌面已恢复在线，但仍停在旧提交；同步前需本人确认本地那份未跟踪的旧版 `langgraph_rag_service.py` 怎么处理（不会擅自动它）。
