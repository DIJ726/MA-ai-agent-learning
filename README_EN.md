# MA-ai-agent-learning

English | [中文](README.md)

## Introduction

A practice-and-artifact repository for an eight-week self-study program on AI Agents. It walks from raw LLM calls, a ReAct skeleton, tools and memory to custom MCP servers, LangGraph workflow orchestration, multi-agent collaboration and a RAG knowledge-base pipeline — one week at a time, with every step backed by offline self-tests.

- 26 Python modules under `src/` and 72 pytest unit tests under `tests/`, plus in-process observability, a minimal FastAPI service and a Docker deployment skeleton.
- Every self-test runs offline: intent routing, tool calls, retrieval, fallbacks and error branches are asserted without any API key. The real LLM path is enabled by `DASHSCOPE_API_KEY` in a local `.env`.
- Daily notes live in `notes/` and stage retrospectives in `blog/`; the reasoning behind each trade-off stays in the repository.

> Secrets are read only from a local `.env` and are never written into code, notes or commits. `.env` is excluded by `.gitignore`.

## Repository layout

```text
.
├── src/                  # all runtime code (flat modules; entry: python src/<module>.py)
│   ├── chat_with_llm.py          # LLM call layer (chat_completion / chat_json, retry + JSON fallback)
│   ├── min_agent.py / tools.py / memory.py      # W3 ReAct skeleton, tool registry, memory
│   ├── mcp_*_server.py / mcp_db_tool.py / mcp_client.py   # W4 custom MCP servers, client and DB bridge
│   ├── langgraph_*.py            # W5/W6 LangGraph workflows (intent routing, customer service, RAG service)
│   ├── rag_retriever.py          # W6 section-aware chunking, embedding, retrieval, rerank, context builder
│   ├── graphrag_min_demo.py      # W6 rule-based graph + entity linking + 2-hop expansion (vs. plain RAG)
│   ├── crew_*.py                 # W6 multi-agent skeleton (crew, review/rework, tool use)
│   ├── observability.py          # W7 trace/span, JSON logs, metrics, token cost meters
│   └── agent_api.py              # W7 minimal REST API (FastAPI) with auth and uniform error handling
├── tests/                # W8 pytest suite: conftest.py + 7 test files, 72 cases
├── docker/               # Dockerfile and docker-compose.yml (build context is the repo root)
├── scripts/              # make_pdf_corpus.py: Markdown corpus -> real Chinese PDF via headless chromium
├── docs/                 # MCP call-chain archives, RAG module map, PDF corpus source, Inspector screenshots
├── notes/                # daily study notes (2026-11-08 .. present)
├── blog/                 # stage retrospectives (drafts)
├── resume/               # resume drafts: project experience (ready to paste) + requirement-by-requirement JD mapping + application kit (public repo, no contact details)
├── interview/            # interview talking points (Chinese): why LangGraph, MCP vs. function calling, RAG recall optimisation
├── data/                 # knowledge corpus and local SQLite sample DB (generated/ignored files excluded)
├── LICENSE               # MIT License
├── requirements.txt / README.md / README_EN.md
```

## Architecture

The repository is organised in four layers — access, orchestration, capability and infrastructure. Every module is runnable on its own and testable offline; `agent_api.py` is currently the only externally facing entry point.

```mermaid
flowchart TB
    subgraph ACCESS[Access layer]
        API[agent_api.py · FastAPI REST /health /chat /traces /metrics · X-API-Key auth · uniform error handling]
        CLI[CLI entry · python src/xxx.py for per-module offline self-tests]
    end
    subgraph ORCH[Orchestration · LangGraph StateGraph]
        WF1[langgraph_customer_service.py · intent routing · tool calls · interrupt human confirmation]
        WF2[langgraph_rag_service.py · retrieval as its own node · score threshold · no LLM call on miss]
        WF3[langgraph_intent_routing.py · conditional routing skeleton · MemorySaver persistence]
    end
    subgraph CAP[Capability layer]
        RAG[rag_retriever.py · section-aware chunking · embedding · recall · rerank · incremental index]
        GR[graphrag_min_demo.py · rule-based graph · entity linking · 2-hop expansion]
        TOOLS[tools.py · min_agent.py · ReAct skeleton · tool registry]
        MEM[memory.py · short-term window · long-term facts]
        MCP[mcp_*_server.py · mcp_db_tool.py · mcp_client.py · custom MCP servers and client]
        CREW[crew_* · multi-agent collaboration skeleton]
    end
    subgraph INFRA[Infrastructure layer]
        LLM[chat_with_llm.py · chat_completion / chat_json · retry and JSON fallback]
        OBS[observability.py · trace / span · structured JSON logs · metrics]
        TC[token_cost.py · token estimation and cost conversion]
        STORE[(JSON vector index · SQLite order DB · data/knowledge corpus)]
    end
    API --> WF1
    API --> WF2
    CLI --> WF1
    CLI --> WF2
    CLI --> CREW
    WF1 --> TOOLS
    WF2 --> RAG
    WF3 --> WF1
    RAG --> GR
    RAG --> STORE
    RAG --> LLM
    WF1 --> LLM
    WF2 --> LLM
    TOOLS --> LLM
    TOOLS --> MEM
    TOOLS --> MCP
    MCP --> STORE
    API -. spans and JSON logs .-> OBS
    OBS --> TC
    tests[tests/ · 72 pytest cases] -. offline assertions .-> CAP
```

- Access layer: `agent_api.py` exposes the orchestration layer as REST, creates one Trace per request and emits structured JSON logs.
- Orchestration layer: LangGraph `StateGraph` owns state, conditional edges and multi-turn persistence. The W5 customer-service graph pauses for human confirmation via `interrupt()`; the W6 RAG graph makes retrieval a separate node with three layers of fallback.
- Capability layer: RAG base, GraphRAG comparison, tools/ReAct skeleton, memory, MCP servers and multi-agent skeleton are independent of each other and swappable.
- Infrastructure layer: all model calls go through `chat_with_llm.py` (retry + JSON fallback); observability and token-cost meters are lightweight in-process implementations written for this project.

### Customer-service workflow (W5)

`langgraph_customer_service.py` is a LangGraph `StateGraph`: normalize input -> guard empty input -> classify intent -> four branches. An order-creation intent enters `interrupt()` for human confirmation; an approval triggers a placeholder order, a rejection cancels it. Every tool call goes through `_safe_invoke` so exceptions become readable fallback text. State is persisted per `thread_id` by `MemorySaver`.

```mermaid
flowchart TD
    START([start]) --> normalize[normalize: strip and lowercase]
    normalize --> D1{empty input?}
    D1 -- yes --> empty[empty_node: prompt, no classify, no tool]
    D1 -- no --> classify[classify intent: LLM JSON, keyword fallback]
    classify --> D2{intent}
    D2 -- order_query --> order[order_node: get_order / list_orders]
    D2 -- product_recommend --> product[product_node: recommend_products]
    D2 -- chitchat --> chat[chat_node: LLM reply, fixed fallback on error]
    D2 -- order_create --> confirm[confirm_node: interrupt for human confirmation]
    order --> finalize[finalize: history, turns, steps]
    product --> finalize
    chat --> finalize
    empty --> finalize
    confirm --> D3{decision}
    D3 -- approve --> approved[approved_node: create_order placeholder]
    D3 -- reject --> rejected[rejected_node: cancelled, no order tool call]
    approved --> finalize
    rejected --> finalize
    finalize --> END([end])
```

### RAG + LangGraph service (W6)

`rag_retriever.py` owns the base pipeline (chunk -> embed -> recall -> rerank -> build context). `langgraph_rag_service.py` turns retrieval into a node inside the graph; `graphrag_min_demo.py` is a comparison demo that bypasses the base ranking. Module map and tuning notes: `docs/rag-module.md`.

```mermaid
flowchart TD
    START([user question]) --> normalize[normalize + reset steps and llm_calls]
    normalize --> classify[classify intent]
    classify --> D1{intent}
    D1 -- kb_query --> retrieve[retrieve_node: recall top_k=6, rerank top_n=3, threshold min_score=0.15]
    D1 -- order_query --> order[order_node: MCP order lookup]
    D1 -- chitchat --> chat[chat_node]
    retrieve --> D2{retrieved empty?}
    D2 -- yes --> nohit[no_hit_node: fixed reply, 0 LLM calls]
    D2 -- no --> answer[answer_node: build context and call LLM]
    answer --> finalize[finalize]
    order --> finalize
    chat --> finalize
    nohit --> finalize
    finalize --> END([end])
```

## Tech stack

| Area | Choice (measured version) | Purpose |
|---|---|---|
| Language / runtime | Python 3.12 (3.12.11) | `dataclasses`, `pathlib`, `sqlite3`, `asyncio`, `unicodedata` from the standard library |
| LLM access | Alibaba Cloud Model Studio DashScope (`qwen-plus`) via `requests` + `httpx` | `chat_with_llm.py` wraps `chat_completion` / `chat_json` with retry and fallback; key is read only from `.env` |
| Workflow orchestration | LangGraph 1.2 (1.2.24) + `MemorySaver` checkpointer | W5 customer service, W6 RAG service, intent routing |
| MCP | official Python SDK `mcp` 2.3.0 | stdio custom servers / client, resources and prompt templates, SQLite order DB bridge |
| Web service | FastAPI 0.168.3 + uvicorn 0.55.0 + pydantic 2.14.4 | `agent_api.py` REST endpoints, `X-API-Key` auth, healthcheck |
| RAG retrieval | in-repo `rag_retriever` (offline 256-dim hashing embedder / optional DashScope embeddings) | section-aware chunking, recall, rerank, context builder, JSON index persistence and incremental indexing; no external vector DB |
| Document parsing | pypdf 7.3.1 | PDF text loading for the knowledge base (PDFs are generated artifacts, not committed) |
| Testing | pytest 9.2.0 | 72 offline cases under `tests/`; `conftest.py` injects `src/` into `sys.path` and provides shared fixtures |
| Observability | in-repo `observability.py` | trace / span, token and cost estimation, JSON logs, metrics, ring buffer |
| Deployment | Dockerfile + Docker Compose + `.dockerignore` | container entry `python src/agent_api.py --serve`; **compose has not been executed yet** |

The dependency list is `requirements.txt`; nothing beyond it is required.

## Quick start

Prerequisites: Python 3.11+ (measured on 3.12.11). For the real DashScope path, create a `.env` at the repository root with `DASHSCOPE_API_KEY=...` (all offline self-tests work without it).

```bash
# install dependencies (pytest included)
python -m pip install -r requirements.txt

# unit tests (offline, 72 cases)
python -m pytest tests -q

# W5 customer-service workflow (offline: fake classifier / fake chat LLM injected)
python src/langgraph_customer_service.py

# W6 RAG entries (all offline; the last one prints a side-by-side comparison)
python src/rag_retriever.py
python src/langgraph_rag_service.py
python src/graphrag_min_demo.py --compare

# W7 observability + FastAPI service (offline self-tests: fake LLM / fake tools / offline hashing embedder)
python src/observability.py
python src/agent_api.py

# real server (needs DASHSCOPE_API_KEY in .env at repo root; binds 127.0.0.1:8000 by default; auth is on only when API_ACCESS_KEY is non-empty)
python src/agent_api.py --serve

# rebuild the PDF corpus (requires chromium; output is gitignored)
python scripts/make_pdf_corpus.py

# containers (requires Docker; run from repo root; not executed as of 2026-12-22)
docker compose -f docker/docker-compose.yml up --build
```

- All entry points live under `src/`: run `python src/xxx.py` directly (`src/` then lands on `sys.path` so sibling top-level imports work). For other launch styles (e.g. `uvicorn agent_api:app`) add `src/` to `PYTHONPATH` or pass `--app-dir src`.
- Path anchors: `.env` and `data/` stay at the repository root; modules in `src/` locate the root with `Path(__file__).resolve().parent.parent`.
- Real default path: classification and chit-chat go through `chat_with_llm`, tool dispatch goes through `tools.execute_tool`; requires `DASHSCOPE_API_KEY` in `.env`.
- For self-tests, `ServiceDeps` injects fake classifiers / chat / executors so every branch and fallback can be asserted offline.
- On the RAG side, `resolve_embedder('auto')` uses DashScope when a key is present and falls back to the offline hashing embedder (256-dim) otherwise; `.env` is not read at import time.
- Self-tests pin `CORE_DOCS` (two markdown files, 16 chunks after the 2026-12-19 section-aware chunking) as the baseline and never scan directories, so extra files in `data/knowledge/` cannot silently break quantified assertions.

## Demo

Real output excerpts captured on 2026-12-22 from the final tree (offline path, no key required).

> Note: timings and trace ids differ between runs; the excerpts below are verbatim from one run.

**1. Unit tests**

```text
$ python -m pytest tests -q
........................................................................ [100%]
72 passed in 6.74s
```

**2. GraphRAG vs plain RAG (`--compare`)**

```text
$ python src/graphrag_min_demo.py --compare

问题：无线鼠标 M2 的质保是多久
  命中实体：无线鼠标 M2、鼠标类  候选 22
  传统 RAG：0.360 after-sales-handbook.pdf#11 | 0.349 product-catalog.md#2 | 0.331 after-sales-handbook.pdf#8
  图增强  ：0.545 product-catalog.md#2 | 0.359 product-catalog.md#7 | 0.259 after-sales-handbook.pdf#5
     2 跳：全品类 -has_policy-> 7天质量问题换新
     2 跳：全品类 -has_policy-> 15天质量问题换新
```

(The question and hits are Chinese because the knowledge corpus is Chinese.)

**3. RAG base self-test (`rag_retriever.py`, excerpt)**

```text
[7] 空召回兜底：LLM 调用 0 次，回答「未检索到相关资料」
[12] 增量入库：零变更 embed 0 次；改 1 篇只 embed 9 块；删 1 篇移除生效，均与全量重建一致
[14] 重试退避：429/503 后第三次成功（等 0.5s、1.0s）；400 重试 0 次；429 连败 3 次用尽即抛；超时重试 1 次成功；检索失败降级不调 LLM

=== RAG 自测通过：切分 + 建库 + 召回 + 重排 + 拼接 + 端到端问答 + 空召回兜底 + 增量入库 + 失败重试退避 ===
```

**4. RAG + LangGraph service self-test (`langgraph_rag_service.py`, excerpt)**

```text
[7] 未命中兜底（LLM 调用 0 次）：知识库里没有检索到与这个问题相关的资料（候选 0 条，均低于相关度阈值）；可以说得具体些（比如型号），或转人工客服。
[8] 检索异常兜底：知识库检索暂时不可用：RuntimeError: 向量库连接断开；请稍后重试，或转人工客服。

=== RAG+LangGraph 融合自测通过：检索作为独立节点 + 阈值过滤 + 未命中/检索异常/生成异常兜底 + 订单分流 + 多轮持久化 ===
```

**5. FastAPI service: offline self-test and real server**

```text
$ python src/agent_api.py
[7] GET /metrics：requests=7 errors=0 avg=10.11ms total=¥0.001864 qwen-plus 调用 7 次
[10] 未捕获异常：500 internal_error + trace_id=tr_be73ffef6765；request.error 已写日志；errors→1
[11] 日志脱敏：23 行 JSON 日志中不含用户原文、API Key、DASHSCOPE 字样
```

```text
$ python src/agent_api.py --serve
$ curl -s http://127.0.0.1:8000/health
{"status":"ok","service":"rag-customer-service","traces_buffered":0}
# response header carries x-trace-id, e.g. tr_11993ca2cd8a
```

- The 11 offline assertions in `python src/agent_api.py` inject fake LLM / fake tools only: no key is read and no real HTTP is sent. `--serve` + `/health` was measured on the cloud host on 2026-12-22 (HTTP 200, `--healthcheck` exit code 0).
- **Not included**: demo recording / GIF (not recorded), frontend page (not built), and an end-to-end `POST /chat` response on the real-key path (on the cloud host 2026-12-22 it did not return within 60 seconds; cause not investigated — see Known limitations).

## Technical blog (drafts, not yet published)

All four drafts are written in Chinese and live under `blog/`; none has been published to any platform yet.

| # | Draft | Topic | Week |
|---|---|---|---|
| 1 | [我用 Cursor 搭第一个调大模型的脚本](blog/2026-11-15_first-llm-script.md) | Minimal LLM call, retry / timeout / JSON fallback | W2 |
| 2 | [给 Agent 接上数据库：MCP 实战](blog/2026-11-29_mcp-agent-database.md) | Wrapping the SQLite order DB as an MCP server and wiring it into a ReAct agent | W4 |
| 3 | [从 0 搭一个带知识库的客服 Agent](blog/2026-12-13_rag-customer-service-agent.md) | RAG chunking / recall / rerank, retrieval as a LangGraph node, GraphRAG comparison | W6 (2nd planned publishable post) |
| 4 | [用 Cursor 从零开发多智能体销售系统](blog/2026-12-24_cursor-multi-agent-sales-system.md) | Mapping the generic components to a multi-agent sales scenario: LangGraph service flow + CrewAI-style trio + RAG + Cursor-mode prompt templates | W8 (3rd planned publishable post) |

Post 4 keeps the plan's original title. Its intro and section 10 state plainly that Cursor is not installed on the machine (the Cursor part is a workflow and prompt templates, not screenshots or a recording), that the repository contains no CRM-style sales product, and that the sales roles are a mapping of existing generic components (the trio's sample roles are "researcher → writer → reviewer").

## Progress

| Week | Theme | Main artifacts |
|---|---|---|
| W1–W2 | LLM calls, JSON / SSE, token cost, conversation history | `chat_with_llm.py`, `stream_chat.py`, `token_cost.py`, `memory.py` |
| W3 | ReAct skeleton, function calling, tool routing | `min_agent.py`, `tools.py` |
| W4 | MCP server / client, order DB bridge, knowledge resources | `mcp_*_server.py`, `mcp_db_tool.py`, `mcp_client.py` |
| W5 | LangGraph state-machine orchestration | `langgraph_min_graph.py`, `langgraph_intent_routing.py`, `langgraph_customer_service.py` |
| W6 | Multi-agent skeleton, RAG pipeline, GraphRAG comparison, PDF corpus | `crew_*.py`, `rag_retriever.py`, `langgraph_rag_service.py`, `graphrag_min_demo.py`, `scripts/make_pdf_corpus.py` |
| W7 (deferred) | Original theme: A2A protocol + full-stack deployment; only the Sunday observability + minimal deployment skeleton were delivered | `observability.py`, `agent_api.py`, `docker/Dockerfile`, `docker/docker-compose.yml`, `.dockerignore` |
| W8 (2026-12-21–12-27) | Wrap-up: `src/` `tests/` `docs/` `docker/` layout, unit tests, bilingual README, license, release prep | `tests/` (72 pytest cases), `src/`, `docker/`, `README.md`, `README_EN.md`, `LICENSE`, `blog/` (4th draft), `resume/` (resume draft + JD mapping + application kit), `interview/` (interview talking points) |

Notes:

- W7 checkpoints: 0/3 met (two agents delegating via A2A: not done; FastAPI + frontend + `docker compose` one-click start: FastAPI offline tests pass and compose files exist, but there is no frontend and compose has never been executed; demo video/GIF: not done). W7 is deferred, not claimed as achieved. The full W7 backlog is listed in `notes/2026-12-20_observability-and-deploy.md` section 6.
- Earlier notes are written in Chinese; see `notes/` for the day-by-day record (2026-11-08 .. 2026-12-27) and `blog/` for stage retrospectives.
- 2026-12-23 (Wed): added the MIT `LICENSE`; expanded `.gitignore` (`.env.*`, caches, virtualenvs, editor files, logs, `data/rag_index.json`); `requirements.txt` now declares `pydantic>=2` explicitly, carries the measured versions as comments and was verified in a fresh venv (72 passed, 19 scripts exit 0); commit history audited for secrets / large files / noise commits (no real key was ever committed; history was not rewritten — see `notes/2026-12-23_license-gitignore-requirements.md`, written in Chinese).
- 2026-12-24 (Thu): wrote the fourth blog draft `blog/2026-12-24_cursor-multi-agent-sales-system.md` (W8; 3rd planned publishable post) using only real W3–W6 code and offline self-test outputs, with Cursor's three modes (Chat / Composer / Agent) described as a workflow with prompt templates; added the "Technical blog" section above linking all four drafts; README updated with a W8 checkpoint snapshot (as of 12/24: README / diagram / demo excerpts / MIT licence done; blog links in place but none published; resume not written yet). No code or test changes; `pytest tests -q` → 72 passed, 18 offline scripts + `graphrag_min_demo.py --compare` exit 0. See `notes/2026-12-24_cursor-blog.md` (Chinese).
- 2026-12-25 (Fri): wrote the resume drafts (all Chinese, since the target postings are Chinese). `resume/README.md` holds the header placeholders (name / phone / school are placeholders — this is a public repo), the project-experience section ready to paste (5 bullets) and a skills list graded by real evidence. `resume/jd-mapping.md` maps 19 requirements distilled from six public postings (Liepin, Zhaopin, 360 campus, Guopin, Meitu, Tianfu — search snippets only, no real target JD obtained yet) to verifiable evidence in this repo: 8 directly proven, 4 partial, 5 not proven (not written on the resume: Docker in practice, official CrewAI, vector databases, RAGAS-style evaluation, A2A, Cursor hands-on, production launch), 2 to fill in truthfully. No code or test changes; `pytest tests -q` → 72 passed, 18 offline scripts + `graphrag_min_demo.py --compare` exit 0. See `notes/2026-12-25_resume-jd-mapping.md` (Chinese).
- 2026-12-26 (Sat): wrote the interview talking points (all Chinese) in `interview/interview-qa.md` — a one-minute answer card plus a section per question (why LangGraph / MCP vs. traditional function calling / how to improve RAG recall), each with a 30-second answer, a comparison or principles, repo evidence (files, constants, measured numbers), pitfalls, likely follow-ups and "what not to say". Honest boundaries are stated: the repo's function calling is a text ReAct protocol (the native `tools` field is not wired), and production checkpointers, query rewriting, hybrid retrieval, cross-encoder reranking and an evaluation set are not implemented. No code or test changes; `pytest tests -q` → 72 passed, the 8 scripts behind these three topics + `graphrag_min_demo.py --compare` exit 0. See `notes/2026-12-26_interview-talking-points.md` (Chinese).
- 2026-12-27 (Sun, W8 final check): confirmed via the GitHub connector that the repository is `public` (`private=false`, `visibility=public`, GitHub detects the licence as MIT, default branch `main`), and that anonymous access to raw README and the source tarball returns HTTP 200; no repository setting was changed. **No application was actually submitted**: applying requires the owner's recruiting-platform account, real contact details and a real target JD, none of which the assistant can supply or do on the owner's behalf. A search that day found 旺小宝's open intern role is an "algorithm intern" whose BOSS Zhipin snippet asks for a master's degree, 5 days/week for 6 months and leans towards training algorithms (search snippet only, page not opened) — a hard mismatch for a bachelor's student. Added `resume/application-kit.md` (Job-fit check, five bachelor-eligible candidate roles from search snippets, BOSS greeting and e-mail templates, 10-minute pre-submission checklist, application log; all placeholders, no personal data) and linked it from `resume/README.md`. Final regression: `pytest tests -q` → 72 passed, 18 offline self-test scripts + `graphrag_min_demo.py --compare` all exit 0. **W8 checkpoint final result: 0 of 3 fully met, all 3 partial (`[~]`)**: public/README/diagram/MIT licence confirmed but no demo recording/GIF; four blog drafts linked in README but none published; resume draft + 19-requirement mapping + application kit done, but no real target JD, placeholders unfilled and no application submitted. See `notes/2026-12-27_w8-final-checkpoint.md` (Chinese).

## Known limitations

- **PDF corpus depends on chromium**: PDFs are generated artifacts and not committed; rebuilding requires `chromium` / `chrome` locally. Text layers may contain Kangxi radical code points depending on the font; the PDF loader normalises U+2E80–U+2FDF as a fallback. Visual line breaks inside PDF text are kept as-is (not merged).
- **Real LLM / embedding paths are not continuously verified end-to-end**: self-tests rely on injected fake LLMs. On 2026-12-22 the cloud host started `agent_api.py --serve` and `GET /health` returned 200 with `x-trace-id`, but `POST /chat` on the real `chat_with_llm` path did not return within 60 seconds; the cause (key validity / outbound network of the cloud host) was not investigated.
- **`docker compose up` not verified**: `docker/Dockerfile`, `docker/docker-compose.yml` and `.dockerignore` only passed YAML and structural static checks — no Docker engine was available on either machine.
- **`agent_api` is minimal**: non-streaming, no frontend, no A2A; token counts and costs are local estimates from `token_cost.estimate_tokens` (spans marked `estimated=True`), not official usage or billing.
- **Observability is a lightweight in-process implementation, not OpenTelemetry**: no cross-process trace propagation, no log rotation.
- **RAG technical debt**: no MMR de-duplication (#4), weak entity disambiguation for model numbers (#6), narrow score-threshold margin with GraphRAG weights not re-tuned for the new chunks (#8). See section 8 of `docs/rag-module.md`.
- **Product recommendations and order creation are placeholders**: recommendations come from a local static catalog; `create_order` is a local stub with no inventory, payment or order system behind it.
- **Launch after the directory migration**: entry points are under `src/` (`python src/xxx.py` or `python src/agent_api.py --serve`); `tests/` relies on `tests/conftest.py` to put `src/` on `sys.path`. Tool exceptions only produce fallback text — no automatic retry or human-handoff queue yet.

## License

Licensed under the [MIT License](LICENSE) (© 2026 DIJ726). The copyright holder line uses the GitHub account name; change the first line of `LICENSE` if a legal name is preferred.
