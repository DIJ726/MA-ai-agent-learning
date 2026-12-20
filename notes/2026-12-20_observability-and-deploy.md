# 2026-12-20（W7 周日）可观测：结构化日志 / 调用链 / 成本监控 + 部署骨架

## 0. 先说清楚：计划原文终于读到了，W7 前面六天跑偏了

Windows 桌面 12/11–12/19 离线，`C:\Users\Ma\Desktop\机器人\制定八周学习计划_2026-11-07_20-15.md`
一直读不到；12/20 桌面恢复在线，第一次读到 W7 原文（第 112–127 行）：

> 第 7 周（12/14–12/20）：A2A 协议 + 全栈工程化部署
> 本周目标：A2A 智能体互通 + FastAPI + Docker 部署（全栈/AI Native 能力证明）。

| 日期 | 学习待办 | 编码待办 | 实际 |
|---|---|---|---|
| 周一 12/14 | A2A 原理：Agent Card、任务委派 | 双 Agent 最小 A2A 实现 | 做的是 PDF 检索增强（W6 检查点②） |
| 周二 12/15 | 销售 Agent → 售后 Agent 任务委托 | 用 A2A 串起两个 Agent | 做的是 GraphRAG 规则抽取修复 |
| 周三 12/16 | FastAPI 基础：路由、Pydantic、依赖注入 | 把 Agent 封装为 REST API | 做的是 GraphRAG 图路径事实 |
| 周四 12/17 | 接口鉴权、流式返回、异常处理 | 完善后端接口 | 做的是 RAG 增量入库 |
| 周五 12/18 | Docker 基础镜像 + docker-compose.yml | 容器化整个项目 | 做的是 RAG 重试退避 |
| 周六 12/19 | 简单前端（Gradio/Streamlit） | 前端调后端展示对话 | 做的是分节切块 |
| 周日 12/20 | 可观测：日志、调用链、成本监控 + 部署验证 | 一键 docker compose up 跑通 | 本笔记 |

结论：12/14–12/19 的产物是真实改进，但**不属于 W7 原文待办**；W7 周一到周六全部欠账，
按计划「检查点没通过就顺延，不强行赶进度」，**W7 整体顺延**，不追认达成。

## 1. 今日学习要点（可观测三件套）

- **日志：要机器可读，不要散装 print。** 一行一条 JSON，字段固定 `ts / level / event / trace_id` + 业务字段；
  容器按 stdout/stderr 按行采集，`event=trace.end` 能直接过滤出每次请求的耗时与花费。
  红线：**不把用户原文、API Key 写进日志**，只记长度和计数（`query_chars`、`prompt_chars`、`steps`）。
- **调用链：一次请求一条 Trace，内部按阶段切 Span。** 每个 Span 有 `span_id / parent_id / kind / 耗时 / 状态 / error`；
  嵌套用「contextvar 存当前 Trace + Trace 内部栈找父 Span」：contextvar 在线程和 asyncio 任务间天然隔离，
  并发请求不串链。链路文本形如 `agent.chat → llm.classify → retrieve → llm.answer`，慢/错在哪段一眼可见。
- **成本监控：token × 单价，分「官方 usage」和「本地粗估」两种口径。** 本次没接真实 LLM 响应里的 usage，
  用 `token_cost.estimate_tokens` 粗估并标 `estimated=True`；单价取 token_cost.py 里核实过的 qwen-plus 参考价
  （输入 0.0008、输出 0.002 元/千 token），未登记模型回落 default。Trace 汇总单次花费，CostMeter 跨请求累计
  （请求数 / 错误数 / 错误率 / 平均耗时 / 按模型分组）。**粗估不是账单**，真实费用以百炼控制台为准。
- **工程边界：这是进程内自研轻量实现，不是 OpenTelemetry。** 没有跨进程 trace 头透传、没有日志落盘轮转；
  多实例部署要接 OTel 或日志采集器才有全局调用链——面试被问「怎么做的可观测」要如实说清这一点。

## 2. 今天交付了什么

| 文件 | 内容 |
|---|---|
| `observability.py`（568 行） | `Price` 价格表、`Span / Trace` 调用链数据结构、`CostMeter` 累计指标、`Tracer`（trace / span 上下文、JSON 日志、环形缓冲、`record_usage`）；8 组离线自测 |
| `agent_api.py`（512 行） | FastAPI 最小 REST：`GET /health`、`POST /chat`、`GET /traces`、`GET /metrics`；请求级 Trace 中间件 + `X-Trace-Id` 响应头；`traced_deps` 给检索 / 三类 LLM / 工具包 Span；`X-API-Key` 鉴权（`API_ACCESS_KEY` 非空才启用）；400 / 401 / 422 / 500 统一 JSON 兜底；11 组离线自测 |
| `Dockerfile` | `python:3.12-slim` → 装 requirements → `CMD python agent_api.py --serve`；`.env` 不进镜像 |
| `docker-compose.yml` | 单服务 `api`：build `.`、`8000:8000`、`env_file: .env`、healthcheck 走 `agent_api.py --healthcheck` |
| `.dockerignore` | 排除 `.git / __pycache__ / .env* / *.log / data/rag_index.json / docs/screenshots / blog / notes` |
| `requirements.txt` | 追加 `fastapi>=0.115`、`uvicorn>=0.30`、`pypdf>=5`（pypdf 是 12/14 起就在用但一直没登记的） |

只新增文件 + 改 `requirements.txt` / `README.md`，未动任何既有 `.py`（RAG / LangGraph / Crew 代码零改动）。

## 3. 自测与验证（云主机 `/home/user/.venv-langgraph/bin/python`，均为离线，exit 0）

- `observability.py` 8 组：
  - `[1]` 假时钟精确断言：`retrieve 10.0ms → embed.query 4.0ms → llm.answer 40.0ms`，子 Span `parent_id` 指向 `retrieve`；
  - `[2]` 1200 输入 + 300 输出 @ qwen-plus = ¥0.00156；未知模型回落 default；
  - `[3]` Span 内抛异常 → Span / Trace 都标 error，异常继续往外抛，`meter.errors=1`；
  - `[4]` 5 行日志逐行 `json.loads` 成功，`trace.end` 带 status / duration_ms / cost_cny，ERROR 行带 trace_id；
  - `[5]` `keep=3` 跑 4 条留 3 条，`meter.requests` 仍为 4（统计不随缓冲淘汰）；
  - `[6]` `requests=4 errors=1 error_rate=0.25 avg=14.25ms total=¥0.00156 by_model=qwen-plus×1`；
  - `[7]` 无活跃 Trace 时 `span()` 给哑 Span，不入账、不进缓冲；
  - `[8]` 双线程并发：各 Trace 只含自己的 Span（`work.A` / `work.B`），主线程 `current()` 为 None。
- `agent_api.py` 11 组（TestClient + 假 LLM / 假工具 / 离线哈希向量）：
  - `[1]` `GET /health` 200，响应头 `X-Trace-Id=tr_…`，`trace.end` 落 JSON 日志；
  - `[2]` `POST /chat`「K87 键盘多少钱？」→ `kb_query`，链路 `normalize → classify → retrieve → answer → finalize`，引用 2 条，`cost=¥0.000693`（粗估），`elapsed≈25ms`；
  - `[3]` `GET /traces` 取回调用链：`agent.chat → llm.classify 1.5ms [201+25 tok ¥0.000211] → retrieve 0.5ms → llm.answer 0.08ms [533+28 tok ¥0.000482]`，4 个 Span 都以 `agent.chat` 为父；`/traces` 自身不列进结果；
  - `[4]` 两个 LLM Span 都 `estimated=True`、`model=qwen-plus`，`trace.cost` 等于两者之和；
  - `[5]` 同 thread 第二轮走 5 节点，本轮 Trace 独立 4 Span；
  - `[6]` 订单分流：`normalize → classify → order → finalize`，Span 含 `tool.get_order`，不进检索；
  - `[7]` `/metrics`：`requests=7 errors=0 avg≈6.6ms total=¥0.001864`，闲聊再 +2 次 qwen-plus 调用（classify + chat）；
  - `[8]` 鉴权：`API_ACCESS_KEY` 配置后 `/chat /traces /metrics` 无头 / 错头 401，对头 200，`/health` 始终 200；
  - `[9]` 空消息 400 `empty_message`；超长 400 `message_too_long`；缺字段 422 `invalid_request`；
  - `[10]` 未捕获异常 → 500 `internal_error` + trace_id，`request.error` ERROR 日志，`errors` +1，Trace 状态 error；
  - `[11]` 日志脱敏：23 行 JSON 日志里不含用户原文、API Key、DASHSCOPE 字样。
- 真起服务验证（云主机，离线无密钥）：`API_PORT=8765 python agent_api.py --serve` → `curl /health` 200 且带 `x-trace-id`；
  `API_PORT=8765 python agent_api.py --healthcheck` 退出码 0；`/metrics` 返回 `requests=2, traces_in_buffer=2`。
- 部署文件静态校验：`yaml.safe_load(docker-compose.yml)` 结构断言通过（单服务 `api`、端口 `8000:8000`、`env_file: ['.env']`、healthcheck 4 段）；Dockerfile 关键字与 `.dockerignore` 排除项静态检查通过。
- 回归：`rag_retriever.py` 14 组、`langgraph_rag_service.py` 14 组、`graphrag_min_demo.py`（含 `--compare`）、`langgraph_customer_service.py` 13 例、crew 三件套均 exit 0（安装 fastapi 时 pydantic 升到 2.14.4，回归未见影响）。

## 4. 没验证 / 没做的（如实）

- **`docker compose up` 没跑通——根本没跑。** Windows 与云主机都没有 Docker 引擎（`docker` 命令不存在、无 WSL 发行版）；
  Windows 上装 Docker Desktop 属系统级安装且需用户批准，未擅自装。Dockerfile / compose 只做了语法与结构自检。
- **真实 DashScope 路径没有经 `agent_api` 端到端验证。** 云主机 .env 无密钥；Windows 有密钥但 GitHub 不可达、
  其仓库停在旧提交 `52246cb` 且 venv 没装 fastapi。所以「真实 LLM + 真实 embedding 走 /chat」未验证；
  新代码只在 `RagServiceAgent` 外圈包了 Span，内层真实路径最后一次实测仍是 12/11。
- **周五 / 周六待办没做**：前端页面、容器化构建、A2A 双 Agent、SSE 流式返回、Demo 视频/GIF 全部欠账。

## 5. 对照 W7 检查点（2026-12-20 周日最终核对）

- [ ] 两个 Agent 通过 A2A 完成一次任务委派 —— **未做**（周一 / 周二待办欠账）。
- [ ] FastAPI 接口 + 前端页面 + docker-compose.yml 一键启动成功 —— **未达成**：FastAPI 最小接口离线自测通过、compose 文件已写；但无前端页面，且 `docker compose up` 未实际运行。
- [ ] 录一段 Demo 视频/GIF —— **未做**。
- 结论：W7 检查点 0/3，按计划顺延，不判定达成。

## 6. 留给后面（顺延清单）

1. `a2a_min_demo.py`：Agent Card（`/.well-known/agent.json`）+ 销售 Agent 向售后 Agent 任务委派（最小 JSON-RPC）。
2. 前端页面（静态 HTML 或 Streamlit）调 `/chat`；SSE 流式 `/chat/stream`。
3. 装 Docker 后实际 `docker compose up --build`，再用 `curl /health` 与 `/chat` 留截图 / GIF。
4. `agent_api` 的真实 usage 口径：从 `chat_with_llm.chat_with_usage` 拿官方 token 回填 Span（现在是本地粗估）。
