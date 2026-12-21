'''agent_api.py 单元测试：FastAPI 最小 REST（/health /chat /traces /metrics）+ 鉴权 + 校验 + 500 兜底 + 日志脱敏。

全部离线：假分类型 / 假回答 / 假闲聊 / 假工具 + 离线哈希索引，不读 .env、不发真实 HTTP。
'''
from __future__ import annotations

import io
import json
import logging

import pytest
from fastapi.testclient import TestClient

import agent_api
from agent_api import ApiConfig, create_app
from langgraph_rag_service import (INTENT_CHITCHAT, INTENT_KB, INTENT_ORDER,
                                   _ORDER_KEYWORDS, _find_order_id, default_deps)

logging.disable(logging.INFO)  # 别让 TestClient 每条请求的 INFO 日志刷屏

NL = chr(10)


class Fakes:
    def __init__(self):
        self.calls = {'answer': 0, 'classify': 0, 'chat': 0, 'tool': 0}

    def answer(self, messages):
        self.calls['answer'] += 1
        return '（假 LLM）K87 键盘售价 ¥329.00，办公打字适用 [1]。'

    def classify(self, messages):
        self.calls['classify'] += 1
        text = messages[-1]['content']
        if _find_order_id(text) or any(k in text for k in _ORDER_KEYWORDS):
            return {'intent': INTENT_ORDER, 'reason': '订单'}
        if any(k in text for k in ('规格', '价格', '保修', '质保', '售后', '多少钱', 'K87')):
            return {'intent': INTENT_KB, 'reason': '查资料'}
        return {'intent': INTENT_CHITCHAT, 'reason': '闲聊'}

    def chat(self, _messages):
        self.calls['chat'] += 1
        return '（假 LLM）你好，我是客服。'

    def tool(self, name, arguments):
        self.calls['tool'] += 1
        return '订单 ' + str(arguments.get('order_id')) + '：张伟 / 机械键盘 K87 / ¥329.00 / 已完成'


def make_app(core_index, config=None):
    fakes = Fakes()
    deps = default_deps(index=core_index, answer_llm=fakes.answer, classify_llm=fakes.classify,
                        chat_llm=fakes.chat, tool_executor=fakes.tool)
    log_buf = io.StringIO()
    cfg = config or ApiConfig(api_key=None, keep_traces=50)
    api = create_app(deps=deps, config=cfg, log_stream=log_buf)
    return api, TestClient(api), fakes, log_buf


def log_records(buf):
    return [json.loads(line) for line in buf.getvalue().split(NL) if line.strip()]


def test_health_ok_with_trace_header(core_index):
    _api, client, fakes, buf = make_app(core_index)
    resp = client.get('/health')
    assert resp.status_code == 200
    assert resp.json()['status'] == 'ok'
    trace_id = resp.headers.get('x-trace-id', '')
    assert trace_id.startswith('tr_')
    assert fakes.calls == {'answer': 0, 'classify': 0, 'chat': 0, 'tool': 0}, '健康检查不应触发 LLM / 工具'
    ends = [p for p in log_records(buf) if p['event'] == 'trace.end']
    assert ends and ends[-1]['trace_id'] == trace_id and ends[-1]['status'] == 'ok'


def test_chat_kb_query_flow(core_index):
    api, client, fakes, _buf = make_app(core_index)
    resp = client.post('/chat', json={'message': 'K87 键盘多少钱？', 'thread_id': 'u1'})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert '329.00' in body['reply']
    assert body['intent'] == INTENT_KB
    assert body['thread_id'] == 'u1'
    assert body['steps'] == ['normalize', 'classify', 'retrieve', 'answer', 'finalize']
    assert body['citations'] and body['retrieved']
    assert body['llm_calls'] == 1
    assert body['cost_cny'] > 0
    assert body['trace_id'] == resp.headers['x-trace-id']
    assert fakes.calls['answer'] == 1 and fakes.calls['classify'] == 1

    tr = [t for t in api.state.tracer.recent(limit=20) if t['trace_id'] == body['trace_id']][0]
    assert [sp['name'] for sp in tr['spans']] == ['agent.chat', 'llm.classify', 'retrieve', 'llm.answer']
    assert tr['status'] == 'ok' and tr['span_count'] == 4
    assert all(sp['status'] == 'ok' for sp in tr['spans'])


def test_chat_order_query_uses_tool(core_index):
    api, client, fakes, _buf = make_app(core_index)
    resp = client.post('/chat', json={'message': '帮我查一下订单 SO-20261101', 'thread_id': 'o1'})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body['intent'] == INTENT_ORDER
    assert '张伟' in body['reply']
    assert 'retrieve' not in body['steps']
    assert fakes.calls['tool'] == 1 and fakes.calls['answer'] == 0
    tr = [t for t in api.state.tracer.recent(limit=20) if t['trace_id'] == body['trace_id']][0]
    span_names = [sp['name'] for sp in tr['spans']]
    assert any(name.startswith('tool.') for name in span_names), span_names


def test_chat_chitchat_uses_chat_llm(core_index):
    _api, client, fakes, _buf = make_app(core_index)
    resp = client.post('/chat', json={'message': '今天心情不好想聊聊天', 'thread_id': 'c1'})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body['intent'] == INTENT_CHITCHAT
    assert '我是客服' in body['reply']
    assert fakes.calls['chat'] == 1 and fakes.calls['answer'] == 0


def test_chat_rejects_empty_message(core_index):
    _api, client, _fakes, _buf = make_app(core_index)
    resp = client.post('/chat', json={'message': '   '})
    assert resp.status_code == 400
    assert resp.json() == {'error': 'empty_message'}


def test_chat_rejects_too_long_message(core_index):
    _api, client, _fakes, _buf = make_app(core_index, ApiConfig(api_key=None, max_message_chars=10))
    resp = client.post('/chat', json={'message': '这是一条明显超过十个字符的问题'})
    assert resp.status_code == 400
    body = resp.json()
    assert body['error'] == 'message_too_long'
    assert body['max_chars'] == 10 and body['length'] > 10


def test_chat_missing_field_returns_422_json(core_index):
    _api, client, _fakes, _buf = make_app(core_index)
    resp = client.post('/chat', json={'thread_id': 'x'})
    assert resp.status_code == 422
    body = resp.json()
    assert body['error'] == 'invalid_request'
    assert body['details'] and body['details'][0]['loc'][-1] == 'message'


def test_auth_required_when_api_key_configured(core_index):
    _api, client, _fakes, buf = make_app(core_index, ApiConfig(api_key='unit-test-secret-key'))
    assert client.get('/health').status_code == 200, '健康检查不应被鉴权挡'
    for method, path in (('post', '/chat'), ('get', '/traces'), ('get', '/metrics')):
        kwargs = {'json': {'message': 'K87 键盘多少钱？'}} if method == 'post' else {}
        no_key = getattr(client, method)(path, **kwargs)
        bad_key = getattr(client, method)(path, headers={'X-API-Key': 'wrong'}, **kwargs)
        assert no_key.status_code == 401 and no_key.json()['error'] == 'unauthorized', path
        assert bad_key.status_code == 401, path
    ok = client.post('/chat', json={'message': 'K87 键盘多少钱？'}, headers={'X-API-Key': 'unit-test-secret-key'})
    assert ok.status_code == 200 and '329.00' in ok.json()['reply']
    for path in ('/traces', '/metrics'):
        assert client.get(path, headers={'X-API-Key': 'unit-test-secret-key'}).status_code == 200
    raw_log = buf.getvalue()
    assert 'unit-test-secret-key' not in raw_log and 'secret' not in raw_log.lower()


def test_traces_excludes_current_request(core_index):
    _api, client, _fakes, _buf = make_app(core_index)
    first = client.post('/chat', json={'message': 'K87 键盘多少钱？', 'thread_id': 't1'}).json()
    resp = client.get('/traces?limit=10')
    assert resp.status_code == 200
    body = resp.json()
    ids = [item['trace_id'] for item in body['traces']]
    assert first['trace_id'] in ids
    assert resp.headers['x-trace-id'] not in ids, '正在进行的 /traces 请求不应出现在返回列表'
    assert body['count'] == len(body['traces'])


def test_metrics_accumulate(core_index):
    _api, client, _fakes, _buf = make_app(core_index)
    client.get('/health')
    client.post('/chat', json={'message': 'K87 键盘多少钱？', 'thread_id': 'm1'})
    client.post('/chat', json={'message': '帮我查一下订单 SO-20261101', 'thread_id': 'm2'})
    metrics = client.get('/metrics').json()
    assert metrics['requests'] == 3, metrics
    assert metrics['errors'] == 0
    assert metrics['total_cost_cny'] > 0
    assert metrics['by_model']['qwen-plus']['calls'] == 3, metrics['by_model']
    assert metrics['traces_in_buffer'] >= 3


def test_unhandled_exception_returns_500_json(core_index):
    api, client, _fakes, buf = make_app(core_index)

    def boom():
        raise RuntimeError('模拟未捕获异常')

    api.add_api_route('/__boom', boom, methods=['GET'])
    raw_client = TestClient(api, raise_server_exceptions=False)
    resp = raw_client.get('/__boom')
    assert resp.status_code == 500
    body = resp.json()
    assert body['error'] == 'internal_error' and body['detail'] == 'RuntimeError'
    assert str(body['trace_id']).startswith('tr_')
    errors = [p for p in log_records(buf) if p['event'] == 'request.error']
    assert errors and errors[-1]['level'] == 'ERROR' and 'RuntimeError' in errors[-1]['error']
    assert errors[-1]['trace_id'] == body['trace_id']
    assert api.state.tracer.metrics()['errors'] == 1


def test_logs_do_not_leak_user_text_or_key(core_index):
    _api, client, _fakes, buf = make_app(core_index, ApiConfig(api_key='unit-test-secret-key'))
    client.post('/chat', json={'message': 'K87 键盘多少钱？', 'thread_id': 'l1'},
                headers={'X-API-Key': 'unit-test-secret-key'})
    client.post('/chat', json={'message': '帮我查一下订单 SO-20261101', 'thread_id': 'l1'},
                headers={'X-API-Key': 'unit-test-secret-key'})
    raw_log = buf.getvalue()
    assert 'K87' not in raw_log and 'SO-20261101' not in raw_log, '日志不应记录用户输入原文'
    assert 'DASHSCOPE' not in raw_log
    lines = [line for line in raw_log.split(NL) if line.strip()]
    assert lines and all(isinstance(json.loads(line), dict) for line in lines)


def test_module_level_app_exists():
    assert agent_api.app is not None
    assert any(getattr(route, 'path', '') == '/chat' for route in agent_api.app.routes)
