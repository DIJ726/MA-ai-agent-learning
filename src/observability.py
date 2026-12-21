'''observability.py — 可观测三件套：结构化日志 / 调用链 Span / 成本计量（第 7 周周日产物 2026-12-20）。

对应 W7 周日学习待办「可观测：日志、调用链、成本监控」。三件事各解一个排错问题：

1. **结构化日志**（Tracer.log）：一行一条 JSON，字段固定 ts / level / event / trace_id / 业务字段。
   容器按行采集 stdout/stderr，可直接按 event、trace_id、level 过滤；比自由文本 print
   好的是机器可读、字段稳定。约定：**不把密钥、用户原文写进日志**，只记长度 / 截断摘要。
2. **调用链**（Tracer.trace / Tracer.span）：一次请求一个 Trace，内部按阶段切 Span，
   每个 Span 记 parent_id、耗时、状态与错误。嵌套关系靠 上下文变量（contextvar）找当前 Trace
   + Trace 内部栈找父 Span：contextvars 在线程 / asyncio 任务之间天然隔离，并发请求不串链。
   串起来就是 POST /chat → agent.chat → retrieve / llm.classify / llm.answer 一条链，
   慢在哪一段、错在哪一段一眼可见。
3. **成本监控**（Price / CostMeter）：LLM Span 记输入 / 输出 token 与折算费用（元）；
   Trace 汇总一次请求花费；CostMeter 跨请求累计（请求数、错误数、平均耗时、按模型分组）。
   token 来源两种：真实 API 返回的 usage，或 token_cost.estimate_tokens 本地粗估（标 estimated）。

设计约定（对齐仓库其它模块）：
  - 时钟 clock、ID 生成 id_factory、价格表 price_table、日志输出 log_stream、环形缓冲容量 keep
    全部可注入：离线自测用假时钟拿到精确到毫秒的断言，不读密钥、不发真实请求。
  - 只用标准库；import 阶段无副作用。
  - 没有活跃 Trace 时 span() 给一个哑 Span：调用方不用到处判空，也不会污染 traces。

边界（如实）：
  - 这是进程内自研轻量实现，不是 OpenTelemetry：不跨进程传播 trace 上下文（没有 W3C traceparent
    请求头透传），也不做日志落盘轮转；多实例部署要接 OTel / 日志采集器才有全局调用链。
  - 价格表只放了 token_cost.py 里核实过的 qwen-plus 参考价，未知模型按 default 兜底，
    真实账单以百炼控制台为准；本地粗估 token 与官方 tokenizer 有偏差（estimated=True 标出）。
'''

from __future__ import annotations

import contextvars
import json
import sys
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional, TextIO

NL = chr(10)

# ---------------------------------------------------------------------------
# 一、价格表：元 / 千 token（qwen-plus 参考价与 token_cost.py 保持一致）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Price:
    '''单模型单价（元 / 千 token）。'''

    input_per_1k: float = 0.0008
    output_per_1k: float = 0.002

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        '''按 token 数折算一次调用费用（元）。'''
        return (prompt_tokens / 1000 * self.input_per_1k
                + completion_tokens / 1000 * self.output_per_1k)


# 只列核实过的价目；未登记的模型回落到 default（同 qwen-plus），按账单为准。
PRICE_TABLE: dict[str, Price] = {
    'qwen-plus': Price(input_per_1k=0.0008, output_per_1k=0.002),
    'default': Price(input_per_1k=0.0008, output_per_1k=0.002),
}


# ---------------------------------------------------------------------------
# 二、Span / Trace：一次请求的调用链
# ---------------------------------------------------------------------------
@dataclass
class Span:
    '''调用链上的一个节点（一次检索 / 一次 LLM 调用 / 一次工具调用）。'''

    name: str
    kind: str
    span_id: str
    parent_id: Optional[str]
    started_at: float
    ended_at: Optional[float] = None
    status: str = 'running'
    error: Optional[str] = None
    model: Optional[str] = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0
    estimated: bool = False
    attributes: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_ms(self) -> float:
        if self.ended_at is None:
            return 0.0
        return round((self.ended_at - self.started_at) * 1000, 3)

    def to_dict(self) -> dict[str, Any]:
        return {
            'span_id': self.span_id,
            'parent_id': self.parent_id,
            'name': self.name,
            'kind': self.kind,
            'duration_ms': self.duration_ms,
            'status': self.status,
            'error': self.error,
            'model': self.model,
            'prompt_tokens': self.prompt_tokens,
            'completion_tokens': self.completion_tokens,
            'cost_cny': round(self.cost, 8),
            'estimated': self.estimated,
            'attributes': self.attributes,
        }


@dataclass
class Trace:
    '''一次请求的调用链：按开始顺序收集 Span，汇总耗时 / token / 花费。'''

    trace_id: str
    name: str
    started_at: float
    ended_at: Optional[float] = None
    error: Optional[str] = None
    spans: list[Span] = field(default_factory=list)
    attributes: dict[str, Any] = field(default_factory=dict)
    _stack: list[str] = field(default_factory=list, repr=False, compare=False)

    @property
    def duration_ms(self) -> float:
        if self.ended_at is None:
            return 0.0
        return round((self.ended_at - self.started_at) * 1000, 3)

    @property
    def status(self) -> str:
        if self.ended_at is None:
            return 'running'
        if self.error is not None or any(s.status == 'error' for s in self.spans):
            return 'error'
        return 'ok'

    @property
    def prompt_tokens(self) -> int:
        return sum(s.prompt_tokens for s in self.spans)

    @property
    def completion_tokens(self) -> int:
        return sum(s.completion_tokens for s in self.spans)

    @property
    def cost(self) -> float:
        return sum(s.cost for s in self.spans)

    def find(self, span_id: str) -> Optional[Span]:
        for item in self.spans:
            if item.span_id == span_id:
                return item
        return None

    def chain(self) -> str:
        '''调用链一行文本：按开始顺序，带耗时；出错标 !，LLM 调用带 token 与费用。'''
        parts: list[str] = []
        for item in self.spans:
            text = item.name + ' ' + str(item.duration_ms) + 'ms'
            if item.status == 'error':
                text += ' !'
            if item.model is not None:
                text += ' [' + str(item.prompt_tokens) + '+' + str(item.completion_tokens)
                text += ' tok ¥' + format(item.cost, '.6f') + ']'
            parts.append(text)
        return ' → '.join(parts)

    def summary(self) -> dict[str, Any]:
        return {
            'trace_id': self.trace_id,
            'name': self.name,
            'status': self.status,
            'duration_ms': self.duration_ms,
            'span_count': len(self.spans),
            'error': self.error,
            'prompt_tokens': self.prompt_tokens,
            'completion_tokens': self.completion_tokens,
            'cost_cny': round(self.cost, 8),
            'attributes': self.attributes,
            'chain': self.chain(),
        }

    def to_dict(self) -> dict[str, Any]:
        data = self.summary()
        data['spans'] = [item.to_dict() for item in self.spans]
        return data


# ---------------------------------------------------------------------------
# 三、CostMeter：跨请求累计指标
# ---------------------------------------------------------------------------
@dataclass
class CostMeter:
    '''跨请求累计：请求数 / 错误数 / 总花费 / 总耗时 / 按模型分组的 token 与费用。'''

    requests: int = 0
    errors: int = 0
    total_cost: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_ms: float = 0.0
    by_model: dict[str, dict[str, float]] = field(default_factory=dict)

    def record(self, trace: Trace) -> None:
        '''一条 Trace 结束时入账（统计不随环形缓冲淘汰而丢）。'''
        self.requests += 1
        if trace.status == 'error':
            self.errors += 1
        self.total_cost += trace.cost
        self.prompt_tokens += trace.prompt_tokens
        self.completion_tokens += trace.completion_tokens
        self.total_ms += trace.duration_ms
        for item in trace.spans:
            if item.model is None:
                continue
            slot = self.by_model.setdefault(item.model, {
                'calls': 0, 'prompt_tokens': 0, 'completion_tokens': 0, 'cost_cny': 0.0,
            })
            slot['calls'] += 1
            slot['prompt_tokens'] += item.prompt_tokens
            slot['completion_tokens'] += item.completion_tokens
            slot['cost_cny'] = round(float(slot['cost_cny']) + item.cost, 8)

    def summary(self) -> dict[str, Any]:
        avg_ms = round(self.total_ms / self.requests, 3) if self.requests else 0.0
        error_rate = round(self.errors / self.requests, 4) if self.requests else 0.0
        return {
            'requests': self.requests,
            'errors': self.errors,
            'error_rate': error_rate,
            'avg_ms': avg_ms,
            'prompt_tokens': self.prompt_tokens,
            'completion_tokens': self.completion_tokens,
            'total_cost_cny': round(self.total_cost, 8),
            'by_model': {k: dict(v) for k, v in self.by_model.items()},
        }


# ---------------------------------------------------------------------------
# 四、Tracer：开 Trace / 切 Span / 写 JSON 日志 / 留最近记录
# ---------------------------------------------------------------------------
class Tracer:
    '''可注入时钟与 ID 的调用链收集器；一个进程一个实例即可（agent_api 就是这么用的）。'''

    def __init__(self, clock: Callable[[], float] = time.time,
                 id_factory: Optional[Callable[[str], str]] = None,
                 price_table: Optional[dict[str, Price]] = None,
                 log_stream: Optional[TextIO] = None,
                 keep: int = 200) -> None:
        self._clock = clock
        if id_factory is None:
            def _default_id(prefix: str) -> str:
                return prefix + '_' + uuid.uuid4().hex[:12]
            id_factory = _default_id
        self._new_id = id_factory
        self._prices: dict[str, Price] = dict(PRICE_TABLE if price_table is None else price_table)
        self._log_stream = log_stream
        self._keep = max(1, int(keep))
        self._traces: list[Trace] = []
        self._lock = threading.Lock()
        # 每个 Tracer 实例一个 contextvar：线程 / asyncio 任务各自隔离
        self._current: contextvars.ContextVar[Optional[Trace]] = contextvars.ContextVar(
            'observability_trace_' + uuid.uuid4().hex[:6], default=None)
        self.meter = CostMeter()

    # ---- 价格 ----
    def price_for(self, model: str) -> Price:
        return self._prices.get(model, self._prices['default'])

    # ---- 当前上下文 ----
    def current(self) -> Optional[Trace]:
        return self._current.get()

    def elapsed_ms(self, trace: Optional[Trace] = None) -> float:
        '''Trace 已结束用结束时间，进行中用当前时钟。'''
        tr = trace if trace is not None else self.current()
        if tr is None:
            return 0.0
        end = tr.ended_at if tr.ended_at is not None else self._clock()
        return round((end - tr.started_at) * 1000, 3)

    # ---- 结构化日志 ----
    def log(self, event: str, level: str = 'INFO', **fields: Any) -> dict[str, Any]:
        '''写一条单行 JSON 日志；有活跃 Trace 时自动带 trace_id。返回落盘的字典。'''
        record: dict[str, Any] = {'ts': round(self._clock(), 3), 'level': level, 'event': event}
        tr = self._current.get()
        if tr is not None:
            record['trace_id'] = tr.trace_id
        for key, value in fields.items():
            if value is None and key == 'trace_id':
                continue
            record[key] = value
        if self._log_stream is not None:
            try:
                self._log_stream.write(json.dumps(record, ensure_ascii=False) + NL)
                self._log_stream.flush()
            except Exception:  # noqa: BLE001 - 日志写失败不能把业务打挂
                pass
        return record

    # ---- Trace 上下文 ----
    @contextmanager
    def trace(self, name: str, **attributes: Any) -> Iterator[Trace]:
        '''开一条 Trace：正常退出记 ok，异常退出记 error 并把异常继续往外抛。'''
        trace = Trace(trace_id=self._new_id('tr'), name=name, started_at=self._clock(),
                      attributes=dict(attributes))
        token = self._current.set(trace)
        self.log('trace.start', trace_name=name)
        try:
            yield trace
        except BaseException as exc:
            trace.error = type(exc).__name__ + ': ' + str(exc)[:200]
            raise
        finally:
            trace.ended_at = self._clock()
            self._current.reset(token)
            with self._lock:
                self.meter.record(trace)
                self._traces.append(trace)
                if len(self._traces) > self._keep:
                    del self._traces[:len(self._traces) - self._keep]
            self.log('trace.end', trace_id=trace.trace_id, trace_name=trace.name,
                     status=trace.status, duration_ms=trace.duration_ms,
                     spans=len(trace.spans), cost_cny=round(trace.cost, 8),
                     prompt_tokens=trace.prompt_tokens, completion_tokens=trace.completion_tokens)

    # ---- Span 上下文 ----
    @contextmanager
    def span(self, name: str, kind: str = 'step', **attributes: Any) -> Iterator[Span]:
        '''在最新 Span 下开子 Span（没有父 Span 就挂在 Trace 根上；没有 Trace 给哑 Span）。'''
        trace = self._current.get()
        if trace is None:
            orphan = Span(name=name, kind=kind, span_id=self._new_id('sp'), parent_id=None,
                          started_at=self._clock(), attributes=dict(attributes))
            try:
                yield orphan
            except BaseException as exc:
                orphan.status = 'error'
                orphan.error = type(exc).__name__ + ': ' + str(exc)[:200]
                raise
            else:
                orphan.status = 'ok'
            finally:
                orphan.ended_at = self._clock()
            return
        parent_id = trace._stack[-1] if trace._stack else None
        item = Span(name=name, kind=kind, span_id=self._new_id('sp'), parent_id=parent_id,
                    started_at=self._clock(), attributes=dict(attributes))
        trace.spans.append(item)
        trace._stack.append(item.span_id)
        try:
            yield item
        except BaseException as exc:
            item.status = 'error'
            item.error = type(exc).__name__ + ': ' + str(exc)[:200]
            raise
        else:
            item.status = 'ok'
        finally:
            item.ended_at = self._clock()
            trace._stack.pop()

    # ---- 计量 ----
    def record_usage(self, item: Span, model: str, prompt_tokens: int,
                     completion_tokens: int, estimated: bool = False) -> float:
        '''给一个 Span 记 token 与费用，返回本次折算费用（元）。'''
        price = self.price_for(model)
        item.model = model
        item.prompt_tokens = max(0, int(prompt_tokens))
        item.completion_tokens = max(0, int(completion_tokens))
        item.cost = price.cost(item.prompt_tokens, item.completion_tokens)
        item.estimated = estimated
        return item.cost

    # ---- 读最近记录 ----
    def traces(self) -> list[Trace]:
        with self._lock:
            return list(self._traces)

    def recent(self, limit: int = 20, exclude_trace_id: Optional[str] = None) -> list[dict[str, Any]]:
        '''最近 limit 条 Trace 摘要（旧的在前）；可排除当前正在进行的这条。'''
        with self._lock:
            items = [t for t in self._traces if t.trace_id != exclude_trace_id]
        return [t.to_dict() if t.ended_at is not None else t.summary() for t in items[-max(1, limit):]]

    def metrics(self) -> dict[str, Any]:
        data = self.meter.summary()
        data['traces_in_buffer'] = len(self.traces())
        data['buffer_capacity'] = self._keep
        return data


# ---------------------------------------------------------------------------
# 五、离线自测：假时钟拿精确耗时；假输出流验 JSON 日志；双线程验隔离
# ---------------------------------------------------------------------------
class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def tick(self, ms: float) -> None:
        self.now += ms / 1000.0


def _seq_ids() -> Callable[[str], str]:
    counter = {'n': 0}

    def make(prefix: str) -> str:
        counter['n'] += 1
        return prefix + '_' + str(counter['n'])

    return make


def _self_check() -> None:
    import io
    import threading

    clock = _FakeClock()
    stream = io.StringIO()
    tracer = Tracer(clock=clock, id_factory=_seq_ids(), log_stream=stream, keep=3)

    # 1 调用链嵌套：retrieve 里嵌 embed，parent_id / 耗时精确到毫秒
    with tracer.trace('POST /chat') as tr1:
        with tracer.span('retrieve', kind='retrieval') as s_ret:
            with tracer.span('embed.query', kind='embedding'):
                clock.tick(4)
            clock.tick(6)
        with tracer.span('llm.answer', kind='llm') as s_llm:
            tracer.record_usage(s_llm, 'qwen-plus', 1200, 300, estimated=True)
            clock.tick(40)
        assert tr1.status == 'running', tr1.status
    assert tr1.status == 'ok', tr1.status
    assert tr1.duration_ms == 50.0, tr1.duration_ms
    assert s_ret.duration_ms == 10.0 and s_llm.duration_ms == 40.0, (s_ret.duration_ms, s_llm.duration_ms)
    child = tr1.spans[1]
    assert child.name == 'embed.query' and child.parent_id == s_ret.span_id, child
    assert tr1.find(child.span_id) is child, 'find() 应能按 span_id 取回子 Span'
    assert len(tr1.spans) == 3 and tr1.spans[0].parent_id is None, tr1.spans
    assert tr1.spans[1].parent_id == s_ret.span_id, tr1.spans[1].parent_id
    assert tr1.spans[2].parent_id is None, tr1.spans[2].parent_id
    print('[1] 调用链 ' + tr1.chain())
    assert 'retrieve 10.0ms' in tr1.chain() and 'embed.query' in tr1.chain(), tr1.chain()

    # 2 成本计量：1200 输入 + 300 输出 @ qwen-plus = 0.00096 + 0.0006 = 0.00156 元
    assert abs(s_llm.cost - 0.00156) < 1e-12, s_llm.cost
    assert abs(tr1.cost - 0.00156) < 1e-12, tr1.cost
    assert tr1.prompt_tokens == 1200 and tr1.completion_tokens == 300, (tr1.prompt_tokens, tr1.completion_tokens)
    assert s_llm.estimated is True and s_ret.model is None, (s_llm.estimated, s_ret.model)
    assert tracer.price_for('未登记模型') is tracer.price_for('default'), '未知模型应回落 default'
    assert abs(tracer.price_for('未登记模型').cost(1000, 0) - 0.0008) < 1e-12
    print('[2] 成本：1200+300 tok → ¥' + format(s_llm.cost, '.5f') + '（estimated=True，未知模型回落 default）')

    # 3 错误 Span 与错误 Trace：异常照样结束并记账，异常继续往外抛
    caught = {'hit': False}
    try:
        with tracer.trace('POST /fail') as tr2:
            with tracer.span('tool.lookup', kind='tool'):
                clock.tick(5)
                raise RuntimeError('boom')
    except RuntimeError:
        caught['hit'] = True
    assert caught['hit'], '异常必须继续往外抛'
    assert tr2.status == 'error' and tr2.error is not None and 'RuntimeError: boom' in tr2.error, tr2.error
    bad_span = tr2.spans[0]
    assert bad_span.status == 'error' and 'RuntimeError: boom' in (bad_span.error or ''), bad_span
    assert bad_span.duration_ms == 5.0, bad_span.duration_ms
    assert tracer.meter.errors == 1, tracer.meter.errors
    print('[3] 错误标记：' + tr2.chain() + ' | trace=' + tr2.status + ' / ' + str(tr2.error))

    # 4 结构化日志：单行 JSON 可解析，带 level / event / trace_id，出错请求写 ERROR 行
    raw_lines = [line for line in stream.getvalue().split(NL) if line.strip()]
    parsed = [json.loads(line) for line in raw_lines]
    starts = [p for p in parsed if p['event'] == 'trace.start']
    ends = [p for p in parsed if p['event'] == 'trace.end']
    assert len(starts) == 2 and len(ends) == 2, (len(starts), len(ends))
    assert all(('trace_id' in p and 'ts' in p and 'level' in p) for p in parsed), parsed[:2]
    ok_end = [p for p in ends if p['status'] == 'ok'][0]
    err_end = [p for p in ends if p['status'] == 'error'][0]
    assert ok_end['trace_id'] == tr1.trace_id and ok_end['cost_cny'] == 0.00156, ok_end
    assert err_end['trace_id'] == tr2.trace_id and err_end['spans'] == 1, err_end
    tracer.log('request.error', level='ERROR', error='RuntimeError: boom', trace_id=tr2.trace_id)
    last = json.loads(stream.getvalue().split(NL)[-2])
    assert last['level'] == 'ERROR' and last['event'] == 'request.error' and last['trace_id'] == tr2.trace_id, last
    print('[4] 结构化日志 ' + str(len(raw_lines) + 1) + ' 行均为单行 JSON；trace.end 带 status / duration_ms / cost_cny')

    # 5 环形缓冲：keep=3 时第 4 条挤掉最早一条，但累计指标不丢
    for idx in range(2):
        with tracer.trace('job' + str(idx)):
            clock.tick(1)
    assert len(tracer.traces()) == 3, len(tracer.traces())
    assert [t.name for t in tracer.traces()] == [tr2.name, 'job0', 'job1'], [t.name for t in tracer.traces()]
    assert tracer.meter.requests == 4, tracer.meter.requests
    print('[5] 环形缓冲 keep=3：跑 4 条留 3 条（' + ', '.join(t.name for t in tracer.traces())
          + '），meter.requests 仍为 4')

    # 6 累计指标：请求数 / 错误数 / 错误率 / 平均耗时 / 按模型分组
    summary = tracer.metrics()
    assert summary['requests'] == 4 and summary['errors'] == 1, summary
    assert summary['error_rate'] == 0.25, summary['error_rate']
    assert summary['total_cost_cny'] == 0.00156, summary['total_cost_cny']
    assert summary['avg_ms'] == 14.25, summary['avg_ms']
    assert summary['by_model']['qwen-plus']['calls'] == 1, summary['by_model']
    assert summary['by_model']['qwen-plus']['cost_cny'] == 0.00156, summary['by_model']
    assert summary['traces_in_buffer'] == 3 and summary['buffer_capacity'] == 3, summary
    print('[6] 累计指标：requests=4 errors=1 error_rate=0.25 avg=14.25ms total=¥0.00156 by_model=qwen-plus×1')

    # 7 无活跃 Trace：span() 给哑 Span，不抛错、不写进 traces、不记账
    before_req = tracer.meter.requests
    with tracer.span('orphan.work', kind='step') as orphan:
        clock.tick(3)
    assert orphan.status == 'ok' and orphan.parent_id is None and orphan.duration_ms == 3.0, orphan
    assert tracer.meter.requests == before_req and len(tracer.traces()) == 3, len(tracer.traces())
    print('[7] 无活跃 Trace：哑 Span ' + orphan.name + ' ' + str(orphan.duration_ms) + 'ms，不入账、不进缓冲')

    # 8 并发隔离：两个线程各自开 Trace，Span 与 trace_id 不串
    real_tracer = Tracer(log_stream=None, keep=10)
    barrier = threading.Barrier(2)
    seen: dict[str, Any] = {}

    def worker(tag: str) -> None:
        with real_tracer.trace('thread.' + tag) as tr:
            barrier.wait(timeout=5)
            with real_tracer.span('work.' + tag):
                seen[tag] = (tr.trace_id, tr, real_tracer.current())

    threads = [threading.Thread(target=worker, args=(tag,)) for tag in ('A', 'B')]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=10)
    assert seen['A'][1] is not seen['B'][1], '两条线程拿到了同一个 Trace'
    assert seen['A'][0] != seen['B'][0], seen
    assert seen['A'][2] is seen['A'][1] and seen['B'][2] is seen['B'][1], 'current() 与各自 Trace 不一致'
    assert [s.name for s in seen['A'][1].spans] == ['work.A'], seen['A'][1].spans
    assert [s.name for s in seen['B'][1].spans] == ['work.B'], seen['B'][1].spans
    assert real_tracer.meter.requests == 2, real_tracer.meter.requests
    assert real_tracer.current() is None, '主线程不应残留 Trace'
    print('[8] 并发隔离：线程 A/B 各自 Trace 只含自己的 Span（work.A / work.B），主线程 current() 为 None')

    print(NL + '=== 可观测自测通过：调用链嵌套 + 成本计量 + 错误标记 + 结构化 JSON 日志 '
          '+ 环形缓冲 + 累计指标 + 哑 Span + 并发隔离 ===')


if __name__ == '__main__':
    if sys.argv[1:] == ['--log-demo']:
        demo = Tracer(log_stream=sys.stdout, keep=5)
        with demo.trace('demo.request') as t:
            with demo.span('retrieve', kind='retrieval'):
                time.sleep(0.01)
            with demo.span('llm.answer', kind='llm') as sp:
                demo.record_usage(sp, 'qwen-plus', 100, 50, estimated=True)
                time.sleep(0.02)
        print('chain: ' + t.chain())
        print('metrics: ' + json.dumps(demo.metrics(), ensure_ascii=False))
        raise SystemExit(0)
    try:
        _self_check()
    except AssertionError as exc:
        print('[自测失败] ' + str(exc))
        raise
    except Exception as exc:  # noqa: BLE001 - 兜底给出可读提示，不裸奔堆栈
        print('[运行异常] ' + type(exc).__name__ + ': ' + str(exc))
        raise