'''observability.py 单元测试：Span/Trace 耗时与父子关系 / token 成本 / 指标 / JSON 日志 / 环形缓冲。'''
from __future__ import annotations

import io
import json
import threading

import pytest

import observability as obs
from observability import CostMeter, Price, Tracer


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def tick(self, ms):
        self.now += ms / 1000.0


class SeqIds:
    def __init__(self):
        self.n = 0

    def __call__(self, prefix):
        self.n += 1
        return prefix + '_' + str(self.n)


def make_tracer(keep=200):
    clock = FakeClock()
    ids = SeqIds()
    buf = io.StringIO()
    tracer = Tracer(clock=clock, id_factory=ids, log_stream=buf, keep=keep)
    return tracer, clock, buf


def log_records(buf):
    return [json.loads(line) for line in buf.getvalue().split(chr(10)) if line.strip()]


def test_price_cost():
    assert Price().cost(1000, 1000) == pytest.approx(0.0028)
    assert Price().cost(0, 0) == 0


def test_trace_nested_spans_and_durations():
    tracer, clock, _buf = make_tracer()
    with tracer.trace('POST /chat') as tr:
        with tracer.span('agent.chat', kind='agent') as outer:
            with tracer.span('retrieve', kind='retrieval') as inner:
                clock.tick(10)
        clock.tick(5)
    assert tr.status == 'ok'
    assert tr.duration_ms == pytest.approx(15)
    assert len(tr.spans) == 2
    assert outer.parent_id is None
    assert inner.parent_id == outer.span_id
    assert outer.duration_ms == pytest.approx(10)
    chain = tr.chain()
    assert 'agent.chat 10.0ms' in chain and 'retrieve 10.0ms' in chain, chain


def test_record_usage_accumulates_cost_and_tokens():
    tracer, clock, _buf = make_tracer()
    with tracer.trace('POST /chat') as tr:
        with tracer.span('llm.classify', kind='llm') as s1:
            clock.tick(4)
            tracer.record_usage(s1, 'qwen-plus', 200, 100, estimated=True)
        with tracer.span('llm.answer', kind='llm') as s2:
            clock.tick(40)
            tracer.record_usage(s2, 'qwen-plus', 1200, 300, estimated=True)
    # classify: 200/1000*0.0008 + 100/1000*0.002 = 0.00016 + 0.0002 = 0.00036
    assert s1.cost == pytest.approx(0.00036)
    # answer: 1200/1000*0.0008 + 300/1000*0.002 = 0.00096 + 0.0006 = 0.00156
    assert s2.cost == pytest.approx(0.00156)
    assert s1.estimated is True and s2.model == 'qwen-plus'
    assert tr.prompt_tokens == 1400 and tr.completion_tokens == 400
    assert tr.cost == pytest.approx(0.00192)
    summary = tr.summary()
    assert summary['span_count'] == 2 and summary['cost_cny'] == pytest.approx(0.00192)
    assert summary['prompt_tokens'] == 1400 and summary['completion_tokens'] == 400
    assert 'llm.answer 40.0ms [1200+300 tok' in summary['chain'], summary['chain']


def test_error_trace_is_marked_and_reraised():
    tracer, _clock, buf = make_tracer()
    with pytest.raises(RuntimeError):
        with tracer.trace('POST /chat'):
            with tracer.span('llm.answer', kind='llm'):
                raise RuntimeError('upstream 500')
    traces = tracer.traces()
    assert len(traces) == 1
    tr = traces[0]
    assert tr.status == 'error'
    assert tr.error.startswith('RuntimeError')
    assert tr.spans[0].status == 'error'
    metrics = tracer.metrics()
    assert metrics['requests'] == 1 and metrics['errors'] == 1 and metrics['error_rate'] == 1.0
    ends = [p for p in log_records(buf) if p['event'] == 'trace.end']
    assert ends and ends[-1]['status'] == 'error'


def test_metrics_summary_by_model():
    tracer, clock, _buf = make_tracer()
    for _ in range(3):
        with tracer.trace('POST /chat') as tr:
            with tracer.span('llm.answer', kind='llm') as sp:
                clock.tick(10)
                tracer.record_usage(sp, 'qwen-plus', 1000, 1000)
    with pytest.raises(ValueError):
        with tracer.trace('POST /chat'):
            clock.tick(20)
            raise ValueError('boom')
    metrics = tracer.metrics()
    assert metrics['requests'] == 4
    assert metrics['errors'] == 1
    assert metrics['error_rate'] == pytest.approx(0.25)
    assert metrics['total_cost_cny'] == pytest.approx(0.0084)
    assert metrics['by_model']['qwen-plus']['calls'] == 3
    assert metrics['by_model']['qwen-plus']['cost_cny'] == pytest.approx(0.0084)
    assert metrics['traces_in_buffer'] == 4


def test_json_log_lines_are_parseable():
    tracer, _clock, buf = make_tracer()
    tracer.log('custom.event', level='WARNING', answer=42, ok=True)
    with tracer.trace('GET /health'):
        pass
    records = log_records(buf)
    events = [p['event'] for p in records]
    assert events == ['custom.event', 'trace.start', 'trace.end']
    assert records[0]['level'] == 'WARNING' and records[0]['answer'] == 42
    assert records[-1]['status'] == 'ok'
    assert all('ts' in p for p in records)


def test_ring_buffer_keeps_latest_but_metrics_keep_counting():
    tracer, _clock, _buf = make_tracer(keep=2)
    for i in range(5):
        with tracer.trace('req'):
            pass
    traces = tracer.traces()
    assert len(traces) == 2
    assert [t.trace_id for t in traces] == ['tr_4', 'tr_5']
    metrics = tracer.metrics()
    assert metrics['requests'] == 5
    assert metrics['traces_in_buffer'] == 2 and metrics['buffer_capacity'] == 2
    recent = tracer.recent(limit=1, exclude_trace_id='tr_5')
    assert [t['trace_id'] for t in recent] == ['tr_4']


def test_span_without_trace_is_harmless():
    tracer, clock, _buf = make_tracer()
    with tracer.span('orphan') as sp:
        clock.tick(3)
    assert sp.status == 'ok'
    assert sp.duration_ms == pytest.approx(3)
    assert tracer.traces() == [] and tracer.metrics()['requests'] == 0


def test_traces_are_isolated_between_threads():
    tracer, _clock, _buf = make_tracer()
    seen = {}

    def worker(tag):
        with tracer.trace('thread-' + tag) as tr:
            with tracer.span('work-' + tag) as sp:
                seen[tag] = (tr.trace_id, sp.span_id)

    threads = [threading.Thread(target=worker, args=(tag,)) for tag in ('a', 'b')]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(tracer.traces()) == 2
    for tr in tracer.traces():
        assert len(tr.spans) == 1
        tag = tr.name.split('-')[1]
        assert tr.spans[0].name == 'work-' + tag, '线程串台：Span 挂到了别的 Trace 上'


def test_cost_meter_direct_record():
    meter = CostMeter()
    with tracer_helper() as (tracer, clock):
        with tracer.trace('x') as tr:
            with tracer.span('llm.answer', kind='llm') as sp:
                clock.tick(2)
                tracer.record_usage(sp, 'qwen-plus', 500, 500)
    meter.record(tr)
    summary = meter.summary()
    assert summary['requests'] == 1 and summary['avg_ms'] == pytest.approx(2)
    assert summary['by_model']['qwen-plus']['calls'] == 1
    assert obs.PRICE_TABLE['qwen-plus'].input_per_1k == 0.0008


class tracer_helper:
    '''小上下文管理器：复用 make_tracer 给直接测 CostMeter 的用例。'''

    def __enter__(self):
        tracer, clock, _buf = make_tracer()
        self.buf = _buf
        return tracer, clock

    def __exit__(self, exc_type, exc, tb):
        return False
