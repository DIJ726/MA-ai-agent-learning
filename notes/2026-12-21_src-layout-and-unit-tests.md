# 2026-12-21（W8 周一）整理目录结构 src/ tests/ docs/ docker/ + 补单元测试

## 0. 今天的计划原文

W8（12/21–01/01）：项目收尾 + GitHub 发布 + 简历冲刺。本周目标：把项目打磨成「拿得出手」的作品并正式发布，对齐招聘 JD 写简历。
12/21 桌面再次离线，原文沿用 12/20 读到的第 129–144 行：

| 日期 | 待办 |
|---|---|
| 周一 12/21 | 整理目录结构：src/ tests/ docs/ docker/；补单元测试 ← 本笔记 |
| 周二 12/22 | 写中英文 README：项目简介、架构图、技术栈、快速开始、Demo |
| 周三 12/23 | 加 MIT License、.gitignore、requirements、清理 commit |
| 周四 12/24 | 写第三篇博客《用 Cursor 从零开发多智能体销售系统》 |
| 周五 12/25 | 简历项目栏撰写（对照 JD 逐条映射） |
| 周六 12/26 | 准备面试话术：为何选 LangGraph？MCP vs 传统 function call？RAG 如何优化召回？ |
| 周日 12/27 | 正式将项目设为 Public、投出实习申请（含旺小宝同类岗位） |

## 1. 今日学习要点

- **为什么要有 src/ 布局。** 26 个 `.py` 文件平铺在根目录，看不出哪些是代码、哪些是数据。按职责收拢：`src/` 放全部业务代码，`tests/` 放测试，`docs/` 放设计文档与语料源，`docker/` 放部署文件，`data/` 放运行时语料与索引（不入库的产物在 .gitignore）。
- **迁移最容易踩的坑：`Path(__file__)` 路径锚点。** 代码从根目录下沉一级后，`Path(__file__).resolve().parent` 从「仓库根」变成「src/」，`.env`、`data/knowledge`、`data/orders.db` 全部定位失败。全局 grep `__file__` 只有 6 处，统一改成 `.parent.parent`；`scripts/make_pdf_corpus.py` 本来就在 `scripts/` 下用 `parent.parent`，不用动。
- **扁平模块怎么继续跑。** 没把 26 个文件改造成包（相对导入、`__init__.py` 会牵动所有自测）。Python 运行 `python src/xxx.py` 时自动把脚本所在目录 `src/` 放进 `sys.path[0]`，兄弟模块的 `import rag_retriever` 照常生效。代价：换启动方式要自己补路径——`PYTHONPATH=src` 或 `uvicorn --app-dir src`；测试侧由 `tests/conftest.py` 把 `src/` 插进 `sys.path`。
- **为什么用 git mv。** 移动 + 改内容分开提交前先 `git mv`，Git 按内容相似度识别为重命名（R / RM），历史能跟着文件走；不要复制后删原文件。
- **pytest 基础。** `conftest.py` 是放共享夹具的地方：`@pytest.fixture(scope='session')` 的 `core_index` 整个测试会话只建一次索引（建库比断言慢得多）；`tmp_path` 做增量索引落盘隔离；`pytest.approx` 比浮点金额；`pytest.raises` 断言异常路径。
- **写测试才发现的旧口径（今天只固定现状，不改逻辑）。**
  1. `token_cost.estimate_tokens` 的 `other = len(text) - 汉字数 - len(findall([a-zA-Z0-9]+))`：`findall` 返回的是匹配次数（`hello world` 得 2）而不是字符总数（10），英文被按 0.5/字符多算一遍，`hello world` 返回 7。对中文提问影响小，英文长文本偏高。
  2. `memory.ShortTermMemory.to_messages` 截断窗口后只丢**一条**开头的 assistant；正常成对写入（user/assistant 交替）不会触发，但手工连写两条 assistant 时仍可能以 assistant 开头。
  3. `TOOL_REGISTRY` 是全局可变字典：订单类工具在 `langgraph_rag_service.default_deps()` 时注册进来，所以 tools 的测试只能断言「包含 calculator / get_current_time 且顺序在前」，不能断言精确等于两个。
- **Docker 路径调整的隐蔽坑：compose 变量插值。** `API_ACCESS_KEY: ${API_ACCESS_KEY:-}` 读的是 compose 文件所在目录的 `.env`。compose 迁到 `docker/` 后那里没有 `.env`，插值成空串，而 `environment` 优先级高于 `env_file`，会把 `../.env` 里的值覆盖成空 → 鉴权被静默关掉。修法：删掉这行插值，交给 `env_file: ../.env` 原样传进容器（不设或留空即不鉴权）。

## 2. 今天交付了什么

| 位置 | 变更 |
|---|---|
| `src/`（26 个 `.py`） | 根目录全部业务代码 `git mv` 迁入；仅改 6 处路径锚点：`chat_with_llm.py`、`Dyqwen.py`、`weather_assistant.py` 的 `.env` 路径，`mcp_knowledge_server.py`、`mcp_order_server.py`、`rag_retriever.py` 的 `BASE_DIR / ROOT` |
| `docker/Dockerfile` | 从根目录迁入；构建命令改为 `docker build -f docker/Dockerfile -t ma-ai-agent-learning-api:local .`；入口 `CMD python src/agent_api.py --serve` |
| `docker/docker-compose.yml` | 从根目录迁入；`build.context: ..` + `dockerfile: docker/Dockerfile`、`env_file: ../.env`、healthcheck 改 `python src/agent_api.py --healthcheck`；去掉 `API_ACCESS_KEY` 插值覆盖 |
| `.dockerignore` | 留在仓库根目录不动（构建上下文是根目录，忽略清单必须挂在上下文根） |
| `tests/`（8 个文件） | `conftest.py` + 7 个测试文件共 72 例：`test_tools.py` 10、`test_token_cost.py` 6、`test_memory.py` 7、`test_min_agent.py` 6、`test_rag_retriever.py` 20、`test_observability.py` 10、`test_agent_api.py` 13 |
| `requirements.txt` | 追加 `pytest>=8` |
| `README.md` | 阶段表加 W8（进行中）行与「文件名均在 src/」注；目录结构重画；运行方式全部改为 `python src/...`、加 pytest 与新的 compose 命令；新增「W8 进度」节；已知边界补目录迁移后的启动方式 |
| `docs/` | 原样保留（MCP 调用链存档、`rag-module.md`、`corpus/after-sales-handbook.md`），已经是计划要求的 docs/ |

**推送方式说明（如实）**：云主机 `git push` 无远端凭据（`GITHUB_TOKEN` 也是 401），只能走 GitHub OAuth 连接器；连接器的 `push_files` 只能整文件重传、没有重命名或挪动整目录的接口，而 26 个 `.py` 全量重传约 500KB。实际做法：`tests/`、`docker/`、`notes/`、`README.md`、`requirements.txt` 由连接器整文件推送；26 个 `.py` 的 `git mv` 与 6 处路径锚点改动交给一个临时 GitHub Actions workflow（先跑探针确认 Actions 可用且 `GITHUB_TOKEN` 有 `contents: write`，再由 `github-actions[bot]` 在服务端 `git mv` + 改锚点 + commit + push，自动保留重命名历史）；旧的根目录 `Dockerfile` / `docker-compose.yml` 与临时 workflow、探针文件随后用连接器 `delete_file` 删除。最终远程树与云主机本地提交逐文件比对一致。

## 3. 验证（云主机 `/home/user/.venv-langgraph/bin/python`，全部离线）

- 迁移后脚本回归（19 个脚本 + compare，全部 exit 0）：`observability` 8 组、`agent_api` 11 组、`rag_retriever` 14 组、`langgraph_rag_service` 14 组、`graphrag_min_demo`（含 `--compare`；全量 3 篇 / 33 块，图 25 实体 26 关系）、`langgraph_customer_service` 13 例、crew 三件套、`tools`、`memory`、`min_agent`、`langgraph_intent_routing`、`langgraph_min_graph`、`mcp_hello_server`、`mcp_order_server`、`mcp_knowledge_server`、`mcp_client`、`mcp_db_tool`。
- 路径锚点实测：`rag_retriever` 自测 [1] 建库 16 条、[9] 真实 PDF 1239 字符 + 部首归一化正常 → `data/knowledge` 定位正确；`mcp_order_server` 查到 `SO-20261101 张伟` → `data/orders.db` 定位正确；`mcp_knowledge_server` 读到 `knowledge://agent-guide` 与 PDF blob → 定位正确。
- 单元测试：`python -m pytest tests -q` → **72 passed（约 3 s）**；7 个测试文件各自单独跑一遍也全部通过（13 / 7 / 6 / 10 / 20 / 6 / 10）。
  - 覆盖点：计算器正常求值 / 注入与函数调用拦截 / 除零转错误文本；token 粗估与费用折算；短期记忆窗口截断、长期记忆召回/落盘/删除；ReAct 动作轮与终止轮解析、坏参数降级 `_raw`；分节切块「每块至多一个标题、首行即所属标题」、core 16 块基线、检索命中产品文档、`build_context` 预算、空召回不调 LLM、LLM 失败回退原文、检索失败降级、重试退避（0.5/1.0/2.0/4.0 封顶、只重试 TransientError）、增量入库（未变文档 0 次 embedding、只重建改动篇、无旧索引退回全量）；Trace/Span 父子与耗时、成本累计、错误标记并上抛、指标按模型分组、环形缓冲淘汰不影响统计、无 Trace 的哑 Span、双线程隔离；`/health`、知识库 / 订单 / 闲聊三条链路、`/traces` 排除当前请求、`/metrics` 累计、401 鉴权、400 空消息 / 超长、422 缺字段、500 兜底、日志不含用户原文与密钥。
- 迁移后真起服务（云主机，离线无密钥）：在仓库根目录 `API_HOST=127.0.0.1 API_PORT=8765 python src/agent_api.py --serve` → `curl /health` 200，响应体 `status` 为 `ok` 且响应头带 `x-trace-id`；`API_PORT=8765 python src/agent_api.py --healthcheck` 退出码 0。说明 `src/agent_api.py` 作为入口时兄弟模块导入正常。
- 部署文件静态检查：`yaml.safe_load(docker/docker-compose.yml)` 解析通过，`build={'context': '..', 'dockerfile': 'docker/Dockerfile'}`、`env_file=['../.env']`、healthcheck 4 段、确认已无 `environment` 覆盖；`docker/Dockerfile` 含 `COPY requirements.txt ./`、`COPY . .`、`CMD python src/agent_api.py --serve` 且无 ASCII 双引号；`.dockerignore` 13 条排除项仍含 `.git` / `.env` / `notes` / `blog`。

## 4. 没验证 / 没做的（如实）

- **`docker compose -f docker/docker-compose.yml up --build` 仍未实际执行**：Windows 与云主机都没有 Docker 引擎。迁移后的路径解析（`context: ..`、`dockerfile: docker/Dockerfile`、`env_file: ../.env`）只是按 Compose 规范推断，未实跑验证。
- **`agent_api` 容器入口未在容器里验证**：`CMD python src/agent_api.py --serve` 只在本机做了迁移后的等价验证（见第 3 节：`src/agent_api.py --serve` + `/health` 200 + `--healthcheck` 0），没有在容器里跑过。
- **没有改造成可安装包**：没有 `pyproject.toml`、没有 `src/__init__.py`，`pip install -e .` 不可用；模块间仍是顶层绝对导入。计划原文只要求整理目录，未要求打包。
- `sqlite3` 的 `data/orders.db`、`data/knowledge/*.pdf` 是本地生成物 / 不入库文件，云主机副本里存在但 clone 后需重建（PDF 走 `scripts/make_pdf_corpus.py`，订单库首次运行自动建表种子）。
- W7 欠账（A2A 双 Agent、前端页面、SSE 流式、容器实测、Demo GIF）今日未动，仍挂着。

## 5. 周末检查点

W8 检查点在 1/1 前核对（项目 Public、README/Demo/架构图/License 齐全、3 篇博客链接挂进 README、简历每条要求有对应证明）；今天才周一，不提前判定。

## 6. 留给后面

1. 周二中英文 README 时同步更新架构图（目录已变：入口在 `src/`）。
2. 周三清理 commit 时一并决定：12/12 的 4 个试错提交是否整理（改写历史需强推，待用户拍板）。
3. `estimate_tokens` 的英文多算、`ShortTermMemory` 连续 assistant 边界，两处旧口径是否修，待用户决定（今日只写 characterization 测试固定现状）。
4. 有 Docker 引擎后第一件事：`docker compose -f docker/docker-compose.yml up --build`，`curl /health`、`/chat` 留截图。
