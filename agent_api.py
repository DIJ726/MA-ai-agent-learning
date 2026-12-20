'''agent_api.py — 把 RAG 客服 Agent 封装成 FastAPI 服务 + 请求级可观测（第 7 周周日产物 2026-12-20）。

背景（如实）：W7 计划原文直到 2026-12-20 桌面恢复在线才读到，本周主题是「A2A 协议 + 全栈工程化部署」。
12/14–12/19 实际做的是 RAG 技术债（见 README W7 进度），不属于 W7 原文待办；
周一~周六（双 Agent A2A 委派 / FastAPI 鉴权·流式·异常完善 / docker 容器化 / 前端页面）**顺延未做**。
今天（周日）只落地「可观测 + 部署验证」里能在这台机器上离线验证的部分：

  - 给既有 RAG 客服 Agent（langgraph_rag_service.RagServiceAgent）套一层最小 REST 接口；
  - 接上 observability.py 的三件套：结构化 JSON 日志 / 调用链 Span / token 与费用计量；
  - 写 Dockerfile + docker-compose.yml + .dockerignore 部署骨架（**本机无 Docker 引擎，未实际构建运行**）。

接口（最小集，不扩功能）：
  GET  /health   → {'status': 'ok', ...}
  POST /chat     → 入参 {'message': str, 'thread_id': str = 'default'}；返回回复 + 节点链路 + 花费
  GET  /traces   → 最近请求的调用链（环形缓冲，默认留 200 条；?limit=N 取最近 N 条）
  GET  /metrics  → 跨请求累计：请求数 / 错误数 / 错误率 / 平均耗时 / 总花费 / 按模型分组

鉴权（周四待办里「接口鉴权」的最小实现）：环境变量 API_ACCESS_KEY 非空时，
/chat、/traces、/metrics 需要请求头 X-API-Key 匹配，否则 401 JSON；未设置时不鉴权（本地开发 / 离线自测）。

可观测落地方式：
  - 中间件给每个 HTTP 请求开一条 Trace，响应头回 X-Trace-Id，请求结束写一条 trace.end JSON 日志；
  - traced_deps 把注入的检索 / 三类 LLM / 工具各包一层：每次调用一个 Span，记耗时、状态、错误；
    LLM Span 用 token_cost.estimate_tokens 对输入输出粗估 token，按 observability.PRICE_TABLE
    折算费用并标 estimated=True —— **是本地粗估，不是官方账单数**（没有从响应 usage 取值）；
  - 未捕获异常统一兜底成 500 JSON {'error': 'internal_error', ..., 'trace_id': ...}，日志写 ERROR 行；
  - 请求体校验失败 422 JSON；空消息 / 超长消息 400 JSON。

边界（如实）：
  - 非流式（SSE 流式返回属周四待办，未做）；无前端页面（周六待办，未做）；无 A2A（周一 / 周二待办，未做）。
  - 真实路径依赖 .env 的 DASHSCOPE_API_KEY（默认依赖 default_deps() 在首次 /chat 时才装配，import 不读 .env）；
    离线自测全部注入假 LLM / 假工具 / 离线哈希向量，不读密钥、不发真实 HTTP。
  - 进程内单实例：会话走 MemorySaver，重启即丢；多实例要换持久化 checkpointer（本次不做）。
  - Dockerfile / docker-compose.yml 只做过 YAML 语法自检，**未执行 docker build / docker compose up**。
'''

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Any, Callable, Optional

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

import observability as obs
from langgraph_rag_service import RagDeps, RagServiceAgent, default_deps
from token_cost import estimate_tokens

NL = chr(10)
ENV_KEY_NAME = 'API_ACCESS_KEY'
AUTH_HEADER = 'X-API-Key'
TRACE_HEADER = 'X-Trace-Id'


# ---------------------------------------------------------------------------
# 一、配置与请求体
# ---------------------------------------------------------------------------
@dataclass
class ApiConfig:
    '''服务配置。api_key 为 None / 空串表示不鉴权（本地开发 / 离线自测）。'''

    api_key: Optional[str] = None
    keep_traces: int = 200
    max_message_chars: int = 2000
    log_llm_usage: bool = True


class ChatRequest(BaseModel):
    '''POST /chat 请求体（Pydantic 校验：message 必填字符串，thread_id 可选）。'''

    message: str
    thread_id: str = 'default'


def _llm_model_name() -> str:
    '''与 chat_with_llm.LLM_MODEL_NAME 对齐；延迟 import，避免模块加载阶段读 .env。'''
    from chat_with_llm import LLM_MODEL_NAME
    return LLM_MODEL_NAME


# ---------------------------------------------------------------------------
# 二、依赖包一层 Span：检索 / LLM / 工具调用自动进调用链
# ---------------------------------------------------------------------------
def traced_deps(deps: RagDeps, tracer: obs.Tracer, cfg: ApiConfig) -> RagDeps:
    '''返回包了 Span 的新 RagDeps：耗时、状态、错误进调用链；LLM 调用另记粗估 token 与费用。'''

    def retriever(query: str) -> tuple[list[Any], list[Any]]:
        with tracer.span('retrieve', kind='retrieval', query_chars=len(query)) as sp:
            candidates, kept = deps.retriever(query)
            sp.attributes['candidates'] = len(candidates)
            sp.attributes['kept'] = len(kept)
            return candidates, kept

    def wrap_llm(name: str, fn: Callable[[list[dict]], Any]) -> Callable[[list[dict]], Any]:
        def wrapped(messages: list[dict]) -> Any:
            prompt_text = ''.join(str(m.get('content', '')) for m in messages)
            with tracer.span(name, kind='llm', messages=len(messages),
                             prompt_chars=len(prompt_text)) as sp:
                out = fn(messages)
                if cfg.log_llm_usage:
                    out_text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
                    tracer.record_usage(sp, _llm_model_name(), estimate_tokens(prompt_text),
                                        estimate_tokens(out_text), estimated=True)
                return out
        return wrapped

    def tool_executor(name: str, arguments: dict[str, Any]) -> str:
        safe_args = {str(k): str(v)[:60] for k, v in (arguments or {}).items()}
        with tracer.span('tool.' + str(name), kind='tool', arguments=safe_args):
            return deps.tool_executor(name, arguments)

    return RagDeps(
        retriever=retriever,
        answer_llm=wrap_llm('llm.answer', deps.answer_llm),
        classify_llm=wrap_llm('llm.classify', deps.classify_llm),
        chat_llm=wrap_llm('llm.chat', deps.chat_llm),
        tool_executor=tool_executor,
        top_k=deps.top_k,
        top_n=deps.top_n,
        max_chars=deps.max_chars,
        min_score=deps.min_score,
        embedder_name=deps.embedder_name,
    )


# ---------------------------------------------------------------------------
# 三、create_app：路由 + 中间件 + 异常兜底
# ---------------------------------------------------------------------------
def create_app(deps: Optional[RagDeps] = None, config: Optional[ApiConfig] = None,
               tracer: Optional[obs.Tracer] = None,
               log_stream: Optional[Any] = None) -> FastAPI:
    '''装配 FastAPI 应用。deps 为空时首次 /chat 才走 default_deps()（读 .env + 建索引）。'''
    if config is None:
        config = ApiConfig(api_key=(os.environ.get(ENV_KEY_NAME) or None))
    cfg = config
    if tracer is None:
        tracer = obs.Tracer(log_stream=(sys.stdout if log_stream is None else log_stream),
                            keep=cfg.keep_traces)
    holder: dict[str, Optional[RagServiceAgent]] = {'agent': None}

    def get_agent() -> RagServiceAgent:
        '''懒装配：首次请求才建 RAG 服务；之后同进程复用（MemorySaver 里存多轮状态）。'''
        if holder['agent'] is None:
            base = deps if deps is not None else default_deps()
            holder['agent'] = RagServiceAgent(deps=traced_deps(base, tracer, cfg))
        return holder['agent']

    app = FastAPI(title='MA-ai-agent-learning RAG customer service',
                  version='0.1.0',
                  description='第 7 周周日：RAG 客服 Agent 最小 REST 接口 + 可观测三件套')

    # 让 /traces 等路由能拿到同一个 Tracer（不放进模块全局，避免自测相互污染）
    app.state.tracer = tracer
    app.state.config = cfg

    def _auth_failed(request: Request) -> Optional[JSONResponse]:
        if not cfg.api_key:
            return None
        got = request.headers.get(AUTH_HEADER) or ''
        if got != cfg.api_key:
            return JSONResponse(status_code=401, content={
                'error': 'unauthorized',
                'hint': '请求头 ' + AUTH_HEADER + ' 缺失或不匹配',
            })
        return None

    # ---- 中间件：每个请求一条 Trace ----
    @app.middleware('http')
    async def trace_middleware(request: Request, call_next: Callable) -> Any:
        route_name = request.method + ' ' + request.url.path
        with tracer.trace(route_name) as tr:
            request.state.trace_id = tr.trace_id
            # 未捕获异常沿调用栈抛到 ServerErrorMiddleware 的 exception_handler；
            # 这里不吞，trace() 的 finally 会把它记成 error 并正常入账
            response = await call_next(request)
            response.headers[TRACE_HEADER] = tr.trace_id
            tr.attributes['status_code'] = response.status_code
            return response

    # ---- 异常兜底 ----
    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        details = [{'loc': list(err.get('loc', [])), 'msg': str(err.get('msg', ''))}
                   for err in exc.errors()]
        return JSONResponse(status_code=422, content={'error': 'invalid_request', 'details': details})

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        tid = getattr(request.state, 'trace_id', None)
        tracer.log('request.error', level='ERROR',
                   error=type(exc).__name__ + ': ' + str(exc)[:200], trace_id=tid,
                   path=request.url.path)
        return JSONResponse(status_code=500, content={
            'error': 'internal_error',
            'detail': type(exc).__name__,
            'trace_id': tid,
        })

    # ---- 路由 ----
    @app.get('/health')
    async def health() -> dict[str, Any]:
        return {'status': 'ok', 'service': 'rag-customer-service', 'traces_buffered': len(tracer.traces())}

    @app.post('/chat')
    async def chat(payload: ChatRequest, request: Request) -> Any:
        denied = _auth_failed(request)
        if denied is not None:
            return denied
        text = payload.message.strip()
        if not text:
            return JSONResponse(status_code=400, content={'error': 'empty_message'})
        if len(text) > cfg.max_message_chars:
            return JSONResponse(status_code=400, content={
                'error': 'message_too_long', 'max_chars': cfg.max_message_chars,
                'length': len(text),
            })
        thread_id = (payload.thread_id or 'default').strip() or 'default'
        with tracer.span('agent.chat', kind='agent', thread_id=thread_id) as sp:
            agent = get_agent()
            result = await run_in_threadpool(agent.chat, text, thread_id)
            sp.attributes['intent'] = str(result.get('intent', ''))
            sp.attributes['steps'] = list(result.get('steps', []))
            sp.attributes['retrieved'] = len(result.get('retrieved') or [])
        tr = tracer.current()
        return {
            'trace_id': tr.trace_id if tr is not None else None,
            'thread_id': thread_id,
            'reply': result.get('reply', ''),
            'intent': result.get('intent', ''),
            'steps': list(result.get('steps', [])),
            'retrieved': [{'chunk_id': item.get('chunk_id'), 'score': item.get('score')}
                          for item in (result.get('retrieved') or [])],
            'citations': list(result.get('citations') or []),
            'route_note': result.get('route_note', ''),
            'llm_calls': result.get('llm_calls', 0),
            'cost_cny': round(tr.cost, 8) if tr is not None else 0.0,
            'elapsed_ms': tracer.elapsed_ms(tr),
        }

    @app.get('/traces')
    async def list_traces(request: Request, limit: int = 20) -> Any:
        denied = _auth_failed(request)
        if denied is not None:
            return denied
        keep = cfg.keep_traces
        limit = max(1, min(int(limit), keep))
        cur = tracer.current()
        items = tracer.recent(limit=limit, exclude_trace_id=(cur.trace_id if cur is not None else None))
        return {'count': len(items), 'limit': limit, 'traces': items}

    @app.get('/metrics')
    async def metrics(request: Request) -> Any:
        denied = _auth_failed(request)
        if denied is not None:
            return denied
        return tracer.metrics()

    return app


# 模块级实例：uvicorn / docker 用 `agent_api:app` 直接启动；import 阶段不读 .env、不建索引
app = create_app()


# ---------------------------------------------------------------------------
# 四、离线自测：TestClient + 假 LLM / 假工具 / 离线哈希向量
# ---------------------------------------------------------------------------
def _self_check() -> None:
    import io
    import logging

    from fastapi.testclient import TestClient

    logging.disable(logging.INFO)  # 自测时别把 TestClient 每条 HTTP 请求日志刷到屏幕（只影响本进程）

    from langgraph_rag_service import (
        INTENT_CHITCHAT, INTENT_KB, INTENT_ORDER, _ORDER_KEYWORDS, _find_order_id, build_index,
    )
    from rag_retriever import load_core_docs

    docs = load_core_docs()
    index = build_index(docs)

    calls = {'answer': 0, 'classify': 0, 'chat': 0, 'tool': 0}

    def fake_answer(messages: list[dict]) -> str:
        calls['answer'] += 1
        return '（假 LLM）K87 键盘售价 ¥329.00，办公打字适用 [1]。'

    def fake_classify(messages: list[dict]) -> dict:
        calls['classify'] += 1
        text = messages[-1]['content']
        if _find_order_id(text) or any(k in text for k in _ORDER_KEYWORDS):
            return {'intent': INTENT_ORDER, 'reason': '订单'}
        if any(k in text for k in ('规格', '价格', '保修', '质保', '售后', '多少钱', 'K87')):
            return {'intent': INTENT_KB, 'reason': '查资料'}
        return {'intent': INTENT_CHITCHAT, 'reason': '闲聊'}

    def fake_chat(_messages: list[dict]) -> str:
        calls['chat'] += 1
        return '（假 LLM）你好，我是客服。'

    def fake_tool(name: str, arguments: dict[str, Any]) -> str:
        calls['tool'] += 1
        return '订单 ' + str(arguments.get('order_id')) + '：张伟 / 机械键盘 K87 / ¥329.00 / 已完成'

    base_deps = default_deps(index=index, answer_llm=fake_answer, classify_llm=fake_classify,
                             chat_llm=fake_chat, tool_executor=fake_tool)
    log_buf = io.StringIO()
    api = create_app(deps=base_deps, config=ApiConfig(api_key=None, keep_traces=50), log_stream=log_buf)
    client = TestClient(api)

    def log_records() -> list[dict]:
        text = log_buf.getvalue()
        return [json.loads(line) for line in text.split(NL) if line.strip()]

    # 1 /health：200 + 每个响应都回 X-Trace-Id；trace.end 日志落盘
    r_health = client.get('/health')
    assert r_health.status_code == 200 and r_health.json()['status'] == 'ok', r_health.text
    health_tid = r_health.headers.get('x-trace-id', '')
    assert health_tid.startswith('tr_'), r_health.headers
    ends = [p for p in log_records() if p['event'] == 'trace.end']
    assert ends and ends[-1]['trace_id'] == health_tid and ends[-1]['status'] == 'ok', ends[-1:]
    print('[1] GET /health 200，X-Trace-Id=' + health_tid + '，trace.end 已写 JSON 日志')

    # 2 /chat 知识库问答：回复 / 意图 / 节点链路 / 引用 / 花费估算
    r_chat = client.post('/chat', json={'message': 'K87 键盘多少钱？', 'thread_id': 'u1'})
    assert r_chat.status_code == 200, r_chat.text
    body = r_chat.json()
    assert '329.00' in body['reply'], body['reply']
    assert body['intent'] == INTENT_KB and body['thread_id'] == 'u1', body
    assert body['steps'] == ['normalize', 'classify', 'retrieve', 'answer', 'finalize'], body['steps']
    assert body['citations'] and body['retrieved'], body
    assert body['llm_calls'] == 1, body['llm_calls']
    assert body['trace_id'] == r_chat.headers['x-trace-id'], (body['trace_id'], r_chat.headers)
    assert body['cost_cny'] > 0 and body['elapsed_ms'] > 0, body
    chat_tid = body['trace_id']
    print('[2] POST /chat → kb_query，链路 ' + ' → '.join(body['steps']) + '；引用 '
          + str(len(body['citations'])) + ' 条；cost=¥' + format(body['cost_cny'], '.6f')
          + '（粗估）；elapsed=' + str(body['elapsed_ms']) + 'ms')

    # 3 /traces：能按 trace_id 取回调用链；Span 名称与父子关系正确（agent.chat 下挂 retrieve / llm.*）
    r_traces = client.get('/traces?limit=5')
    assert r_traces.status_code == 200, r_traces.text
    listed = r_traces.json()['traces']
    by_id = {item['trace_id']: item for item in listed}
    assert chat_tid in by_id, [item['trace_id'] for item in listed]
    chat_trace = by_id[chat_tid]
    span_names = [sp['name'] for sp in chat_trace['spans']]
    assert span_names == ['agent.chat', 'llm.classify', 'retrieve', 'llm.answer'], span_names
    assert chat_trace['spans'][0]['parent_id'] is None, chat_trace['spans'][0]
    assert all(sp['parent_id'] == chat_trace['spans'][0]['span_id'] for sp in chat_trace['spans'][1:]), span_names
    assert all(sp['status'] == 'ok' for sp in chat_trace['spans']), chat_trace['spans']
    assert chat_trace['status'] == 'ok' and chat_trace['span_count'] == 4, chat_trace
    # /traces 自身这条正在进行的请求不能出现在结果里（exclude current）
    cur_tid = r_traces.headers['x-trace-id']
    assert cur_tid not in by_id, '正在进行的 /traces 请求不应出现在返回列表里'
    print('[3] GET /traces 取回 ' + str(len(listed)) + ' 条；/chat 调用链 ' + chat_trace['chain'])

    # 4 成本口径：llm.classify + llm.answer 两个 Span 都标 estimated，trace.cost = 两者之和
    llm_spans = [sp for sp in chat_trace['spans'] if sp['kind'] == 'llm']
    assert len(llm_spans) == 2 and all(sp['estimated'] for sp in llm_spans), llm_spans
    assert all(sp['model'] == 'qwen-plus' for sp in llm_spans), llm_spans
    expect_cost = round(sum(sp['cost_cny'] for sp in llm_spans), 8)
    assert abs(chat_trace['cost_cny'] - expect_cost) < 1e-9, (chat_trace['cost_cny'], expect_cost)
    assert all(sp['prompt_tokens'] > 0 and sp['completion_tokens'] > 0 for sp in llm_spans), llm_spans
    print('[4] 成本：llm.classify ' + str(llm_spans[0]['prompt_tokens']) + '+' + str(llm_spans[0]['completion_tokens'])
          + ' tok，llm.answer ' + str(llm_spans[1]['prompt_tokens']) + '+' + str(llm_spans[1]['completion_tokens'])
          + ' tok；trace.cost=¥' + format(chat_trace['cost_cny'], '.6f') + '，estimated=True')

    # 5 多轮：同 thread_id 第二轮 turns=2（MemorySaver 在进程内持久化）；节点 Span 仍挂在本轮 Trace 下
    r_chat2 = client.post('/chat', json={'message': 'K87 键盘的售后质保多久？', 'thread_id': 'u1'})
    assert r_chat2.status_code == 200, r_chat2.text
    body2 = r_chat2.json()
    assert body2['intent'] == INTENT_KB and len(body2['steps']) == 5, body2
    snap = api.state.tracer.recent(limit=10, exclude_trace_id=None)
    assert any(t['trace_id'] == body2['trace_id'] and t['span_count'] == 4 for t in snap), [t['span_count'] for t in snap]
    print('[5] 同 thread 第二轮：intent=' + body2['intent'] + '，链路 5 节点，本轮 Trace 独立 4 Span')

    # 6 订单意图：工具调用也是一个 Span（tool.get_order），且不进检索
    r_order = client.post('/chat', json={'message': '帮我查一下订单 SO-20261101', 'thread_id': 'o1'})
    assert r_order.status_code == 200, r_order.text
    order_body = r_order.json()
    assert order_body['intent'] == INTENT_ORDER and '张伟' in order_body['reply'], order_body
    assert 'retrieve' not in order_body['steps'], order_body['steps']
    order_trace = [t for t in api.state.tracer.recent(limit=20, exclude_trace_id=None)
                   if t['trace_id'] == order_body['trace_id']][0]
    order_spans = [sp['name'] for sp in order_trace['spans']]
    assert 'tool.' + 'get_order' in order_spans or any(n.startswith('tool.') for n in order_spans), order_spans
    print('[6] 订单分流：链路 ' + ' → '.join(order_body['steps']) + '；Span ' + ', '.join(order_spans))

    # 7 /metrics：累计指标随请求增长，花费与 /chat 返回值一致（按模型分组）
    m1 = client.get('/metrics').json()
    assert m1['requests'] >= 4, m1
    # 两次 KB 各 classify+answer=4 次，订单 classify 一次（工具不走 LLM），合计 5 次
    assert m1['by_model']['qwen-plus']['calls'] == 5, m1['by_model']
    assert m1['total_cost_cny'] > 0, m1
    before_cost = m1['total_cost_cny']
    before_calls = m1['by_model']['qwen-plus']['calls']
    r_casual = client.post('/chat', json={'message': '今天上海天气怎么样', 'thread_id': 'c1'})
    assert r_casual.status_code == 200 and r_casual.json()['intent'] == INTENT_CHITCHAT, r_casual.text
    m2 = client.get('/metrics').json()
    assert m2['requests'] >= m1['requests'] + 1, (m1['requests'], m2['requests'])
    # 闲聊多 classify + chat 共 2 次 LLM 调用；/metrics 自己结束时才入账，所以请求数只断言「至少 +1」
    assert m2['by_model']['qwen-plus']['calls'] == before_calls + 2, (before_calls, m2['by_model'])
    assert m2['total_cost_cny'] > before_cost, (before_cost, m2['total_cost_cny'])
    print('[7] GET /metrics：requests=' + str(m2['requests']) + ' errors=' + str(m2['errors'])
          + ' avg=' + str(m2['avg_ms']) + 'ms total=¥' + format(m2['total_cost_cny'], '.6f')
          + ' qwen-plus 调用 ' + str(m2['by_model']['qwen-plus']['calls']) + ' 次')

    # 8 鉴权：API_ACCESS_KEY 非空时 /chat /traces /metrics 要 X-API-Key；/health 放行
    secured = create_app(deps=base_deps, config=ApiConfig(api_key='test-secret-key'), log_stream=io.StringIO())
    sc = TestClient(secured)
    assert sc.get('/health').status_code == 200, '健康检查不应被鉴权挡'
    for method, path in (('post', '/chat'), ('get', '/traces'), ('get', '/metrics')):
        kwargs = {'json': {'message': 'K87 键盘多少钱？'}} if method == 'post' else {}
        no_key = getattr(sc, method)(path, **kwargs)
        bad_key = getattr(sc, method)(path, headers={'X-API-Key': 'wrong'}, **kwargs)
        assert no_key.status_code == 401 and no_key.json()['error'] == 'unauthorized', (path, no_key.text)
        assert bad_key.status_code == 401, (path, bad_key.status_code)
    ok = sc.post('/chat', json={'message': 'K87 键盘多少钱？'}, headers={'X-API-Key': 'test-secret-key'})
    assert ok.status_code == 200 and '329.00' in ok.json()['reply'], ok.text
    assert sc.get('/traces', headers={'X-API-Key': 'test-secret-key'}).status_code == 200
    assert sc.get('/metrics', headers={'X-API-Key': 'test-secret-key'}).status_code == 200
    print('[8] 鉴权：未配置密钥不拦；配置后无头 / 错头 401，对头 200，/health 始终 200')

    # 9 入参校验：空消息 400、超长消息 400、缺字段 422（统一 JSON 错误体）
    empty = client.post('/chat', json={'message': '   '})
    assert empty.status_code == 400 and empty.json()['error'] == 'empty_message', empty.text
    short_api = create_app(deps=base_deps, config=ApiConfig(api_key=None, max_message_chars=10),
                           log_stream=io.StringIO())
    sc_short = TestClient(short_api)
    too_long = sc_short.post('/chat', json={'message': '这是一条明显超过十个字符的问题'})
    assert too_long.status_code == 400 and too_long.json()['error'] == 'message_too_long', too_long.text
    assert too_long.json()['max_chars'] == 10 and too_long.json()['length'] > 10, too_long.json()
    missing = client.post('/chat', json={'thread_id': 'x'})
    assert missing.status_code == 422 and missing.json()['error'] == 'invalid_request', missing.text
    assert missing.json()['details'] and missing.json()['details'][0]['loc'][-1] == 'message', missing.json()
    print('[9] 校验：空消息 400 empty_message；超长 400 message_too_long（max_chars=10）；缺字段 422 invalid_request')

    # 10 未捕获异常兜底：动态加一条会抛错的路由 → 500 JSON 带 trace_id，日志 ERROR，指标 errors+1
    def boom() -> None:
        raise RuntimeError('模拟未捕获异常')

    api.add_api_route('/__boom', boom, methods=['GET'])
    bc = TestClient(api, raise_server_exceptions=False)
    before_errors = api.state.tracer.metrics()['errors']
    r_boom = bc.get('/__boom')
    assert r_boom.status_code == 500, r_boom.text
    boom_body = r_boom.json()
    assert boom_body['error'] == 'internal_error' and boom_body['detail'] == 'RuntimeError', boom_body
    assert str(boom_body['trace_id']).startswith('tr_'), boom_body
    err_lines = [p for p in log_records() if p['event'] == 'request.error']
    assert err_lines and err_lines[-1]['level'] == 'ERROR' and 'RuntimeError' in err_lines[-1]['error'], err_lines[-1:]
    assert err_lines[-1]['trace_id'] == boom_body['trace_id'], (err_lines[-1], boom_body)
    after = api.state.tracer.metrics()
    assert after['errors'] == before_errors + 1, (before_errors, after['errors'])
    boom_trace = [t for t in api.state.tracer.recent(limit=20) if t['trace_id'] == boom_body['trace_id']]
    assert boom_trace and boom_trace[0]['status'] == 'error', boom_trace
    print('[10] 未捕获异常：500 internal_error + trace_id=' + str(boom_body['trace_id'])
          + '；request.error 已写日志；errors→' + str(after['errors']))

    # 11 日志不写用户原文与密钥：message 内容与 API key 不出现在日志里
    raw_log = log_buf.getvalue()
    assert 'K87' not in raw_log and 'SO-20261101' not in raw_log, '日志不应记录用户输入原文'
    assert 'test-secret-key' not in raw_log and 'secret' not in raw_log.lower(), '日志不应记录密钥'
    assert 'DASHSCOPE' not in raw_log, raw_log[:200]
    print('[11] 日志脱敏：' + str(len([ln for ln in raw_log.split(NL) if ln.strip()]))
          + ' 行 JSON 日志中不含用户原文、API Key、DASHSCOPE 字样')

    print(NL + '=== FastAPI 封装 + 可观测自测通过：health / chat 检索·订单·闲聊 / traces 调用链 '
          '+ 成本粗估 / metrics 累计 / 鉴权 / 入参校验 / 500 兜底 / 日志脱敏 ===')


# ---------------------------------------------------------------------------
# 五、入口：--serve 起 uvicorn；--healthcheck 给容器健康检查用；默认跑离线自测
# ---------------------------------------------------------------------------
def _healthcheck() -> int:
    '''容器 / 本地探活：请求本机 /health，200 返回 0，其余情况返回 1。'''
    import urllib.request

    url = 'http://127.0.0.1:' + os.environ.get('API_PORT', '8000') + '/health'
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            return 0 if resp.status == 200 else 1
    except Exception:  # noqa: BLE001 - 探活失败一律非 0
        return 1


if __name__ == '__main__':
    args = sys.argv[1:]
    if args[:1] == ['--healthcheck']:
        raise SystemExit(_healthcheck())
    if args[:1] == ['--serve']:
        import uvicorn

        uvicorn.run(app, host=os.environ.get('API_HOST', '127.0.0.1'),
                    port=int(os.environ.get('API_PORT', '8000')))
        raise SystemExit(0)
    try:
        _self_check()
    except AssertionError as exc:
        print('[自测失败] ' + str(exc))
        raise
    except Exception as exc:  # noqa: BLE001 - 兜底给出可读提示，不裸奔堆栈
        print('[运行异常] ' + type(exc).__name__ + ': ' + str(exc))
        raise