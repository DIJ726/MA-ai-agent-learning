# 2026-12-25（W8 周五）简历项目栏撰写（对照 JD 逐条映射）

## 0. 今天的计划原文

今天可用环境只有云主机，Windows 桌面不在线，原文沿用 12/24 读到的 `C:\Users\Ma\Desktop\机器人\制定八周学习计划_2026-11-07_20-15.md` 第 129–146 行 W8 段落，与 12/21–12/24 笔记一致：

| 日期 | 待办 |
|---|---|
| 周一 12/21 | 整理目录结构：src/ tests/ docs/ docker/；补单元测试 |
| 周二 12/22 | 写中英文 README：项目简介、架构图、技术栈、快速开始、Demo |
| 周三 12/23 | 加 MIT License、.gitignore、requirements、清理 commit |
| 周四 12/24 | 写第三篇博客《用 Cursor 从零开发多智能体销售系统》 |
| 周五 12/25 | 简历项目栏撰写（对照 JD 逐条映射）← 本笔记 |
| 周六 12/26 | 准备面试话术：为何选 LangGraph？MCP vs 传统 function call？RAG 如何优化召回？ |
| 周日 12/27 | 正式将项目设为 Public、投出实习申请（含旺小宝同类岗位） |

W8 检查点（1/1 前）：GitHub 项目 Public 发布，README/Demo/架构图/License 齐全 / 3 篇技术博客链接挂进 README / 简历完成，每条招聘要求都有对应证明。

**与往日的差别**：今天没有编码待办，交付物是文字材料（简历底稿 + 映射表），按步骤 4 仍入库到仓库 `resume/` 并写当日笔记。

## 1. 今日学习要点

- **简历项目栏的一条 = 做了什么 + 怎么做（技术名词要能对上代码）+ 可验证的结果。** 结果只写能复跑的数：26 个模块 9455 行、72 个 pytest 用例、18 个离线自测脚本、13 例客服工作流离线断言、14 组 RAG 自测、`top_k=6 → top_n=3`、`max_batch=10`、`0.5s → 1.0s` 重试退避。写不出证明的数字（QPS、准确率提升、用户量）一个不放。
- **「对照 JD」不是把 JD 关键词抄进简历，而是每条要求找一个能当场打开的证明。** 做法：把 JD 要求拆成能力点 → 在仓库定位文件 / 测试 / 自测输出 → 分三档判定：✅ 有直接证明（可写）、🟡 部分具备（可讲原理，不能写「熟练掌握某框架」）、❌ 无证明（不写，被问到就答「没做过」）。
- **今天拿不到本人目标岗位的真实 JD。** 用 2026-12-25 搜到的 6 条公开招聘摘要归纳出 19 条「这类岗位通常要什么」：猎聘（华懋科技东阳研究院 · AI Agent 开发实习生）、智联（广电运通 · 智能体开发实习生）、360 校招（AI 应用开发实习生）、国聘（中雄智图 · AI Agent 平台研发实习生）、美图校招、天府招聘云（萌想科技 · Java 后端 / AI Agent 开发实习生）。文档里写明这是归纳、不是任何一家原文；拿到真实 JD 后把「要求」列换成原句即可重核。
- **三处最容易写过头的地方（今天都没写）：**
  - 写了 `Dockerfile` / `docker-compose.yml` ≠ 会用 Docker——两环境无引擎，从未构建运行 → 只写「了解」，不写「熟练 / 生产部署」；
  - 自研的 Agent/Task/Crew 骨架 ≠ 熟悉官方 CrewAI——没装过 `crewai`，只有 sequential → 🟡；
  - 72 个离线用例全绿 ≠ 真实 LLM 端到端可用——`/chat` 带真实密钥 12/22 起挂起未定位 → 服务化那条判 🟡。
- **公开仓库不放个人信息。** `resume/` 里的姓名、手机号、邮箱、学校、入学年月全用 `〈…〉` 占位，导出的本地文件再填；学号、住址之类一律不进仓库。
- **统计结果**：19 条要求里 ✅ 8（Python 工程能力、LangGraph 编排、工具调用 / ReAct、MCP、RAG 链路、记忆、可观测与降级、测试验证闭环）、🟡 4（RAG 评估指标、真实密钥 `/chat` 端到端、多智能体框架、大模型认知调参）、❌ 5（Cursor 实操、Docker、向量数据库、前端、A2A）、如实填写 2（学历、到岗时间）。

## 2. 今天交付了什么

| 位置 | 变更 |
|---|---|
| `resume/README.md` | **新增**。简历头部占位表；「项目经历」投递版 5 条（LangGraph 客服工作流 / 自研 RAG 检索底座 / 检索可控与 GraphRAG / MCP 与工具调用护栏 / 服务化与可观测）；技能栏按「能写并能自证 / 写过未实跑 / 没用过不写」三级；投递前检查 4 项。 |
| `resume/jd-mapping.md` | **新增**。① 6 条参考 JD 来源与边界 ② 19 条要求池 → 仓库证据 → 判定（✅ 8 / 🟡 4 / ❌ 5 / 如实填写 2）③ 5 条要点 → 证据索引（现场可展示的命令、真实踩过的坑）④ 不能写进简历的 8 种说法 ⑤ 差距清单。 |
| `README.md` | 阶段进度 W8 行加 `resume/`；目录结构加 `resume/`；W8 进度补 12/25 四条；「W8 检查点对照」日期改 12/25，第 3 项 `[ ]` → `[~]`（写明真实 JD 未拿到、其余栏目占位待补）。 |
| `README_EN.md` | 同步：Repository layout 加 `resume/`、W8 行加 `resume/`、notes 范围改到 2026-12-25、Progress 补 2026-12-25 条目。 |
| `notes/2026-12-25_resume-jd-mapping.md` | 本笔记。 |

未改任何代码、测试、依赖与已有文档内容。

## 3. 简历里的说法与仓库证据对照

| 简历里的说法 | 仓库证据（今天核过） |
|---|---|
| 26 个 Python 模块 9455 行；pytest 72 例（7 个测试文件）；18 个离线自测脚本 | `ls src/*.py` / `cat src/*.py \| wc -l`；`grep -c 'def test_' tests/test_*.py` 合计 72；18 个脚本今天逐个跑 exit 0 |
| 客服工作流 13 例离线断言、`interrupt()` 人工确认、`MemorySaver` 按 `thread_id` | `src/langgraph_customer_service.py` 尾行自测汇总（今天复跑原样） |
| `rag_retriever.py` 1045 行、`HashingEmbedder` 256 维、`DashScopeEmbedder` `max_batch=10`、`rerank(top_n=3, alpha=0.6)`、`section-v2`、重试 0.5s→1.0s 封顶 4s | `src/rag_retriever.py` 第 61 / 223 / 250 / 425 / 85–86 行 |
| 检索节点 `top_k=6` / `top_n=3` / `max_chars=600` / `min_score=0.15` | `src/langgraph_rag_service.py` `RagDeps` 第 204–207 行 |
| GraphRAG 25 实体 26 关系、权重 0.45 / 0.25 / 0.30、`MIN_SCORE=0.30`、`--compare` 对照 | `src/graphrag_min_demo.py` 第 44–56 行；今天复跑 `--compare` exit 0 |
| 3 个 stdio MCP Server（hello / order / knowledge）+ 客户端 + 桥接 | `src/mcp_hello_server.py`、`mcp_order_server.py`、`mcp_knowledge_server.py`、`mcp_client.py`、`mcp_db_tool.py` 全部 exit 0 |
| 工具注册表只有 `calculator`（ast 白名单）与 `get_current_time`；步数上限 5；返工上限 1；JSON 重试 3 | `src/tools.py` 第 133 行 `TOOL_REGISTRY`；`min_agent.py:43`；`crew_review_rework.py:138`；`chat_with_llm.py:46` |
| `agent_api.py` 512 行：`/health` `/chat` `/traces` `/metrics`、`X-API-Key`、400/401/422/500 统一 JSON、11 组离线断言 | `src/agent_api.py` 尾行自测汇总（今天复跑原样）；`wc -l` |
| 项目起于 2026-11-04，累计 109 次提交 | `git log --reverse --format='%as %h %s' \| head -1` → `2026-11-04 16c9418 init…`；`git log --oneline \| wc -l` = 109（今天提交前） |

## 4. 验证

- `python -m pytest tests -q` → **72 passed**（4.60s）。
- 18 个离线自测脚本（tools、memory、min_agent、mcp_hello_server、mcp_order_server、mcp_knowledge_server、mcp_client、mcp_db_tool、langgraph_min_graph、langgraph_intent_routing、langgraph_customer_service、rag_retriever、langgraph_rag_service、crew_min_crew、crew_review_rework、crew_agent_tooluse、observability、agent_api）全部 exit 0；`graphrag_min_demo.py --compare` exit 0。
- 简历引用的常量逐条 grep 核对：`DEFAULT_JSON_RETRIES=3`、`DEFAULT_MAX_STEPS=5`、`max_reworks=1`、`RagDeps(top_k=6, top_n=3, max_chars=600, min_score=0.15)`、`HashingEmbedder.dim=256`、`max_batch=10`、`rerank(alpha=0.6)`、`RetryPolicy(base_delay=0.5, max_delay=4.0)`、GraphRAG `ALPHA_VECTOR=0.45 / GAMMA_COVERAGE=0.25 / BETA_GRAPH=0.30`、`MIN_SCORE=0.30` —— 全部与代码一致。
- 文档链接：`resume/README.md` 里 `jd-mapping.md` 相对链接存在；`jd-mapping.md` 6 条 JD 链接原样抄自搜索结果，**未逐条打开原页面**（只读了摘要）。

## 5. 没验证 / 没做的

- **没有拿到旺小宝或任何目标岗位的真实 JD 原文**；要求池是由 6 条公开招聘摘要归纳的，可能多也可能少。
- 6 条招聘信息只看了搜索摘要，没打开原页面逐字核对，发布公司与在招状态可能已变。
- 简历只写了「项目经历 + 技能栏 + 占位头部」；教育经历、自我评价、证书等栏目没有代填（缺真实信息）；没有导出 Word / PDF 文件。
- `resume/` 文档里的「109 次提交」「9455 行」「72 例」是 2026-12-25 快照，之后会变，未做成自动更新。
- W8 检查点当前状态：Public 与 README/Demo/架构图/License —— `[~]`（Demo 无录屏 / GIF）；博客链接挂 README —— `[~]`（4 篇草稿已挂，未发平台）；简历 —— `[~]`（项目栏与映射已完成，真实目标 JD 与其余栏目待本人补）。

## 6. 留给后面

- 周六 12/26：面试话术三题（为何选 LangGraph / MCP vs 传统 function call / RAG 如何优化召回）——今天 `jd-mapping.md` 第 3 节的「真实踩过的坑」可当素材。
- 周日 12/27：确认项目 Public、投出实习申请（含旺小宝同类岗位）、对照 W8 检查点做最终核对。
- 拿到真实 JD 后：把 `resume/jd-mapping.md` 第 2 节「招聘要求」列换成原句，确认每条都能指到一个证据；❌ 项保持不写。
- 可补的硬证据（按性价比）：Docker 实跑 compose（需装 Docker）；`/chat` 真实密钥端到端排查；自写 10–20 题评测集或 RAGAS；A2A 最小 demo；前端页面；Demo 录屏 / GIF。
