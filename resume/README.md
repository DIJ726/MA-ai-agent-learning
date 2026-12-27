# 简历底稿 · AI Agent / 大模型应用开发实习生

> 本目录是 W8 周五（2026-12-25）待办「简历项目栏撰写（对照 JD 逐条映射）」的交付物：
>
> - `README.md`（本文件）：简历头部占位 + 可直接粘贴的「项目经历」投递版（5 条）+ 技能栏 + 投递前检查；
> - [`jd-mapping.md`](jd-mapping.md)：参考 JD 要求池 → 仓库证据 → 判定（有证明 / 部分具备 / 无证明），以及不能写进简历的说法；
> - [`application-kit.md`](application-kit.md)（2026-12-27 补）：投递包——旺小宝岗位硬门槛核对、本科可投候选岗位池、BOSS 打招呼与邮件模板、投递记录表。**实际投递尚未完成**，需本人账号与真实联系方式。
>
> **本仓库是公开的**：本文件不含手机号、邮箱、学号等个人信息，统一用 `〈…〉` 占位；导出 PDF 前只在本地文件里补齐，不要把真实联系方式写回仓库。
>
> 文中数字均为 2026-12-25 仓库快照（`src/` 26 个模块 9455 行、`tests/` 72 例、18 个离线自测脚本、46 篇笔记、4 篇博客草稿），全部可用 `git log` / `pytest` / 脚本复跑核对。

## 一、头部信息（导出前自填）

| 项 | 内容 |
|---|---|
| 姓名 | 〈姓名〉 |
| 联系方式 | 〈手机号〉 ｜ 〈邮箱〉 |
| 求职意向 | AI Agent 开发实习生 / 大模型应用开发实习生 |
| 教育经历 | 〈学校〉 · 〈专业〉 · 〈入学年月〉–〈毕业年月〉（在读） |
| GitHub | https://github.com/DIJ726/MA-ai-agent-learning |
| 其他 | 〈英语等级 / 奖项 / 证书；没有就删掉这一行〉 |

## 二、项目经历（投递版，5 条，可直接粘贴）

### AI Agent 全链路实践项目：从 LLM 调用到检索增强与服务化（个人项目）

**时间**：2026.11 – 2027.01　　**技术栈**：Python 3.12 · LangGraph · MCP · FastAPI · RAG · pytest · Docker（骨架）

**仓库**：https://github.com/DIJ726/MA-ai-agent-learning （MIT License，中英文 README）

- **LangGraph 客服工作流**：用 `StateGraph` 搭建「输入规范化 → 意图分类 → 四类分支（查单 / 推荐 / 闲聊 / 下单）→ 收尾」工作流；下单前用 `interrupt()` 挂起等待人工确认，非批准决策一律不调下单工具；`MemorySaver` 按 `thread_id` 持久化多轮状态；工具调用统一经 `_safe_invoke` 做异常文本兜底。13 例离线断言覆盖空输入、工具异常与拒绝分支。
- **自研 RAG 检索底座**（`rag_retriever.py`，1045 行）：按 Markdown 标题分节切块；离线哈希向量（256 维）与 DashScope embedding（1024 维，每批 ≤ 10 条）可切换；召回 top_k=6 → 重排 top_n=3 → 阈值过滤 → 按字符预算拼接带引用的上下文；按文档 sha256 指纹增量入库（未变更文档 embedding 调用 0 次）；embedding 遇 429/5xx 指数退避重试（0.5s → 1.0s，封顶 4s），400/401 不重试直接失败。14 组离线自测通过。
- **检索可控与成本兜底**：在 LangGraph 中把检索做成独立节点，先写回召回结果再决定是否调 LLM——空召回走固定话术、LLM 调用 0 次，检索异常 / 生成异常分别降级为可读提示并标注原因。另写规则建图 + 实体链接 + 2 跳扩展的 GraphRAG 对照 demo（25 个实体、26 条关系），与纯向量召回对比排序；并修复 PDF 文本层把汉字写成康熙部首码位（U+2E80–U+2FDF）导致关键词假阴性的问题（生成侧换字体 + 载入侧定向归一化）。
- **MCP 与工具调用护栏**：基于官方 Python SDK 写 3 个 stdio MCP Server（hello / SQLite 订单库 `get_order`、`list_orders` / 知识库资源与提示模板）及客户端桥接，让 ReAct Agent 通过 MCP 查到订单库里的订单记录；工具注册表只暴露 `calculator`（ast 白名单求值）与 `get_current_time`；多智能体工具调用加白名单校验（越权调用记为「越权拦截」，不执行）、步数上限与异常兜底。
- **服务化与可观测**：FastAPI 提供 `/health` `/chat` `/traces` `/metrics`，含 `X-API-Key` 鉴权、400/401/422/500 统一 JSON 兜底、请求级 Trace 中间件（响应头 `x-trace-id`）与日志脱敏（断言日志不含用户原文与 API Key）；自研轻量 Trace/Span、结构化 JSON 日志与 token 成本粗估。项目共 26 个 Python 模块（约 9400 行）、72 个 pytest 单元测试与 18 个离线自测脚本，不配密钥即可全部通过。

## 三、技能栏（按真实掌握程度分级，照这个口径写）

- **能写并能自证**：Python 3.12（dataclasses / pathlib / sqlite3 / asyncio 等标准库为主）；LangGraph（StateGraph、条件边、checkpointer、`interrupt()` 人工确认）；MCP 官方 Python SDK（stdio Server / Client、工具、资源、提示模板）；RAG 基础链路（分节切块、向量化、召回、重排、阈值、增量入库、失败重试）；pytest 单元测试与离线自测；requests / httpx；FastAPI + pydantic；pypdf。
- **写过但未实跑验证**：Dockerfile / docker-compose.yml（只过静态自检，本机无 Docker 引擎）；FastAPI 带真实密钥的 `/chat` 端到端（只验证了离线注入路径与 `/health` 实跑）。
- **没用过（投递时不写）**：官方 CrewAI 框架、A2A 协议、Milvus / FAISS / pgvector 等外部向量库、RAGAS 类自动评测、Redis / Kafka、前端框架、Cursor / Claude Code 等 AI 编程工具实操。

## 四、投递前检查

- [ ] 把 `〈…〉` 占位替换成真实信息（只在导出的本地文件里填，不回写仓库）
- [ ] 拿到目标岗位的真实 JD 后，按它的原句重排 `jd-mapping.md` 第 2 节的「要求」列，确认每条要求都能指到一个证据
- [ ] 不写：Docker「熟练 / 生产部署经验」、官方 CrewAI、A2A、真实 LLM 端到端稳定运行、RAGAS 评估、向量数据库 —— 均无证据（详见 `jd-mapping.md` 第 4 节）
- [ ] 导出 PDF，命名 `简历-〈姓名〉-AI Agent 开发实习生.pdf`
