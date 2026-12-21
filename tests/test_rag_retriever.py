'''rag_retriever.py 单元测试：分节切块 / 建库 / 检索 / 问答兜底 / 重试退避 / 增量入库。

全部离线：向量化用 HashingEmbedder，LLM 用假函数，不读 .env、不发 HTTP。
'''
from __future__ import annotations

import pytest

from rag_retriever import (HashingEmbedder, RagIndex, RetryPolicy, TransientError,
                           _retry_call, answer_with_rag, build_context, build_index,
                           chunk_text, retrieve)

NL = chr(10)


# ---------------------------------------------------------------------------
# 一、切块
# ---------------------------------------------------------------------------
def test_chunk_text_section_aware(core_docs):
    text = core_docs['product-catalog.md']
    chunks = chunk_text(text, doc_id='product-catalog.md')
    assert chunks, '切块结果不应为空'
    for chunk in chunks:
        lines = chunk.text.split(NL)
        headings = [line for line in lines if line.startswith('#')]
        assert len(headings) <= 1, chunk.text[:60]
        body_lines = [line for line in lines if line.strip() and not line.startswith('#')]
        assert body_lines, chunk.chunk_id + ' 只有标题没有正文'
        assert chunk.meta['heading'], chunk.chunk_id + ' 应归属某个小节'
        assert chunk.meta['chars'] <= 180, chunk.meta


def test_chunk_text_first_line_is_own_heading(core_docs):
    text = core_docs['product-catalog.md']
    chunks = chunk_text(text, doc_id='product-catalog.md')
    for chunk in chunks:
        assert chunk.text.startswith(chunk.meta['heading']), (chunk.chunk_id, chunk.text[:40])


def test_chunk_text_plain_text_falls_back_to_linear():
    chunks = chunk_text('没有任何标题的纯文本。第二句话接在后面。', chunk_size=10, overlap=2, doc_id='plain')
    assert len(chunks) >= 2
    assert all(chunk.meta['heading'] == '' for chunk in chunks)
    assert all(chunk.meta['chars'] <= 10 for chunk in chunks)


def test_chunk_text_invalid_params():
    with pytest.raises(ValueError):
        chunk_text('abc', chunk_size=0)
    with pytest.raises(ValueError):
        chunk_text('abc', chunk_size=10, overlap=10)
    with pytest.raises(ValueError):
        chunk_text('abc', chunk_size=10, overlap=-1)


def test_chunk_text_empty_returns_empty_list():
    assert chunk_text('   ') == []


# ---------------------------------------------------------------------------
# 二、建库与检索
# ---------------------------------------------------------------------------
def test_build_index_core_docs_baseline(core_index):
    assert core_index.docs == {'agent-guide.md': 8, 'product-catalog.md': 8}
    assert len(core_index.store) == 16
    assert core_index.embedder.name == 'hashing-ngram-256'


def test_retrieve_returns_hits_for_product_question(core_index):
    raw, hits = retrieve(core_index, 'K87 键盘多少钱')
    assert raw and hits, '应召回到候选并重排保留'
    assert hits[0].chunk.doc_id == 'product-catalog.md'
    assert 0 < hits[0].score <= 1.0


def test_retrieve_empty_query_and_empty_store(core_index):
    assert retrieve(core_index, '   ') == ([], [])
    empty = build_index({})
    assert len(empty.store) == 0
    assert retrieve(empty, 'K87') == ([], [])


def test_build_context_respects_budget(core_index):
    raw, hits = retrieve(core_index, 'K87 键盘多少钱')
    context, citations = build_context(hits, max_chars=120)
    assert len(context) <= 120, len(context)
    assert citations and citations[0]['chunk_id'] == hits[0].chunk.chunk_id


# ---------------------------------------------------------------------------
# 三、RAG 问答与失败兜底
# ---------------------------------------------------------------------------
def test_answer_with_rag_calls_llm_with_context(core_index):
    seen = []

    def fake_llm(messages):
        seen.append(messages)
        return 'K87 键盘售价 ¥329.00 [1]'

    result = answer_with_rag(core_index, 'K87 键盘多少钱', llm=fake_llm)
    assert result.answer == 'K87 键盘售价 ¥329.00 [1]'
    assert len(seen) == 1
    assert '【检索资料】' in seen[0][1]['content']
    assert 'K87' in seen[0][1]['content']
    assert result.citations and result.citations[0]['doc_id'] == 'product-catalog.md'


def test_answer_with_rag_empty_query_never_calls_llm(core_index):
    def forbidden(_messages):
        raise AssertionError('空召回不应调用 LLM')

    result = answer_with_rag(core_index, '   ', llm=forbidden)
    assert result.answer == '未检索到相关资料，无法回答该问题。'
    assert result.citations == [] and result.retrieved == []


def test_answer_with_rag_llm_error_falls_back_to_raw_context(core_index):
    def broken(_messages):
        raise RuntimeError('模型超时')

    result = answer_with_rag(core_index, 'K87 键盘多少钱', llm=broken)
    assert result.answer.startswith('【LLM 暂时不可用】RuntimeError')
    assert 'K87' in result.answer, '应回退为检索到的原始资料'
    assert result.citations


def test_answer_with_rag_retrieval_error_degrades(core_index):
    class BoomEmbedder:
        name = 'boom'

        def embed(self, texts, kind='document'):
            raise RuntimeError('向量服务挂了')

    broken_index = RagIndex(embedder=BoomEmbedder(), store=core_index.store, docs=core_index.docs)

    def forbidden(_messages):
        raise AssertionError('检索失败降级时不应调用 LLM')

    result = answer_with_rag(broken_index, 'K87 多少钱', llm=forbidden)
    assert result.answer.startswith('【检索暂时不可用】RuntimeError')
    assert result.citations == [] and result.retrieved == []


# ---------------------------------------------------------------------------
# 四、重试退避
# ---------------------------------------------------------------------------
def test_retry_policy_exponential_backoff_with_cap():
    policy = RetryPolicy()
    assert policy.delay_for(1) == 0.5
    assert policy.delay_for(2) == 1.0
    assert policy.delay_for(3) == 2.0
    assert policy.delay_for(4) == 4.0
    assert policy.delay_for(10) == 4.0


def test_retry_call_retries_transient_then_succeeds():
    slept = []
    state = {'calls': 0}

    def flaky():
        state['calls'] += 1
        if state['calls'] < 3:
            raise TransientError('429')
        return 'ok'

    policy = RetryPolicy(attempts=3, sleep=slept.append)
    assert _retry_call(flaky, policy) == 'ok'
    assert state['calls'] == 3
    assert slept == [0.5, 1.0]


def test_retry_call_gives_up_after_attempts():
    slept = []

    def always_down():
        raise TransientError('503')

    policy = RetryPolicy(attempts=3, sleep=slept.append)
    with pytest.raises(TransientError) as excinfo:
        _retry_call(always_down, policy)
    assert '重试 3 次仍失败' in str(excinfo.value)
    assert slept == [0.5, 1.0]


def test_retry_call_does_not_retry_permanent_error():
    state = {'calls': 0}

    def bad_request():
        state['calls'] += 1
        raise ValueError('400 bad request')

    with pytest.raises(ValueError):
        _retry_call(bad_request, RetryPolicy(attempts=3, sleep=lambda _s: None))
    assert state['calls'] == 1


# ---------------------------------------------------------------------------
# 五、增量入库
# ---------------------------------------------------------------------------
class CountingEmbedder(HashingEmbedder):
    '''包一层计数：记录 embed 被调了几次、一共向量化了几条文本。'''

    name = 'hashing-ngram-256'

    def __init__(self):
        super().__init__()
        self.calls = 0
        self.texts = 0

    def embed(self, texts, kind='document'):
        self.calls += 1
        self.texts += len(texts)
        return super().embed(texts, kind=kind)


def test_incremental_reuses_unchanged_docs(tmp_path):
    index_path = tmp_path / 'idx.json'
    docs = {'a.md': '## 价格' + NL + 'K87 机械键盘售价 329 元。', 'b.md': '## 质保' + NL + '键盘类质保 12 个月。'}
    emb1 = CountingEmbedder()
    build_index(docs, embedder=emb1, index_path=index_path)
    assert emb1.calls == 1

    emb2 = CountingEmbedder()
    idx2 = build_index(docs, embedder=emb2, index_path=index_path, incremental=True)
    assert emb2.calls == 0, '未变文档不应重复调用 embedding'
    assert '复用 2 篇' in idx2.notes[-1], idx2.notes
    assert len(idx2.store) == 2


def test_incremental_rebuilds_only_changed_doc(tmp_path):
    index_path = tmp_path / 'idx.json'
    docs = {'a.md': '## 价格' + NL + 'K87 机械键盘售价 329 元。', 'b.md': '## 质保' + NL + '键盘类质保 12 个月。'}
    build_index(docs, embedder=HashingEmbedder(), index_path=index_path)
    docs['a.md'] = docs['a.md'] + NL + '现货可发。'
    emb3 = CountingEmbedder()
    idx3 = build_index(docs, embedder=emb3, index_path=index_path, incremental=True)
    assert emb3.calls == 1, '只有改动的那篇需要重新向量化'
    assert '复用 1 篇' in idx3.notes[-1] and '重建 1 篇' in idx3.notes[-1], idx3.notes
    assert idx3.docs['a.md'] >= 1


def test_incremental_missing_index_falls_back_to_full(tmp_path):
    index_path = tmp_path / 'not_yet.json'
    emb = CountingEmbedder()
    idx = build_index({'a.md': '## 价格' + NL + 'K87 售价 329 元。'}, embedder=emb,
                      index_path=index_path, incremental=True)
    assert emb.calls == 1, '没有旧索引时应全量建库'
    assert idx.docs == {'a.md': 1}
