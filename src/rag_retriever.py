'''rag_retriever.py — RAG 检索链路（第 6 周周三 + 周四产物）。

计划原文两天编码待办：周三「文档切分 + 建向量库」、周四「RAG 检索链路：
Embedding→召回→重排→拼接 → 接入产品知识库」。周三时间片实际被「Agent 接工具与记忆」
占用，故今天一并补齐。

四段链路：
  1. Embedding：文本 → 稠密向量。默认离线 HashingEmbedder（词 + 中文单字 + 中文双字
     带符号哈希到 256 维再 L2 归一化），接口与 DashScopeEmbedder 一致，可换真实模型。
  2. 召回：VectorStore 暴力余弦 top_k，只留 add / search / save / load 四动作，
     与 Chroma / FAISS 对应能力同形，换库只改这一层。
  3. 重排：向量分 + 查询词覆盖度加权（默认 alpha=0.6），纠正「向量近但答非所问」。
  4. 拼接：按字符预算裁剪，带 [编号] 来源标注，进 system/user 提示交给 LLM 生成。

约定（沿用仓库既有风格）：LLM 与 Embedder 可注入；默认 LLM 懒加载不读 .env；
空库 / 空召回不调 LLM，异常一律兜成可读话术；不引入 chromadb / faiss / numpy
（venv 均未安装），PDF 走可选 pypdf（2026-12-14 起云主机已装 7.3.1），缺失时抛
RuntimeError 并提示改用同名 .md；PDF 文本层的康熙部首在载入时归一化回汉字。
DashScope embedding 的限流 / 超时 / 5xx 按 RetryPolicy 指数退避重试（2026-12-18 加），
400 类永久错误不重试；检索阶段失败降级为可读话术，不再整轮抛错。
切块按 Markdown 标题硬切小节（2026-12-19 改）：块不跨小节，不再出现块首挂 A 节标题、
正文混进 B 节的错配；无标题文档（PDF）仍整篇线性切块；切块规则版本记进索引 meta，
旧规则索引开增量会退回全量重建。

离线自测：python rag_retriever.py
真实问答：python rag_retriever.py --ask 哪款键盘适合办公
'''

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import re
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

# 第 8 周迁入 src/：仓库根目录在上一级（data/ 在根目录）
ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE_DIR = ROOT / 'data' / 'knowledge'
DEFAULT_INDEX_PATH = ROOT / 'data' / 'rag_index.json'

NL = chr(10)
_CJK_LO = chr(0x4E00)
_CJK_HI = chr(0x9FFF)
_WORD_RE = re.compile('[a-z0-9_]+')
_CJK_RE = re.compile('[' + _CJK_LO + '-' + _CJK_HI + ']')
_BREAK_RE = re.compile('[。！？；' + NL + ']+')
_HEADING_RE = re.compile('^#{1,6} .+$', re.M)
_DOC_SUFFIXES = ('.md', '.txt', '.pdf')
#: 自测基线语料：固定的两份 Markdown。自测刻意不做目录扫描——否则 data/knowledge/ 里
#: 多一个文件就会把已量化的断言掀翻（2026-12-14 加 PDF 语料时踩到过）。
CORE_DOCS = ('agent-guide.md', 'product-catalog.md')
#: 切块规则版本，写进索引 meta。规则一改就递增：2026-12-19 从整篇线性切块改成按小节硬切
#: （section-v2），旧索引里按旧规则切出的块不能因为「指纹一样」就被增量复用。
CHUNKER_VERSION = 'section-v2'
# 康熙部首（U+2F00–U+2FDF）与 CJK 部首补充（U+2E80–U+2EFF）：字库里这两个区段的字形
# 和对应汉字共用轮廓，浏览器打印中文 PDF 时文本层会落成部首码位（支→⽀、手→⼿）。
# 用 chr() 拼字符类而不用转义写法：与上面的 _CJK_LO 一致，也避免源码里出现反斜杠转义。
_CJK_RADICAL_RE = re.compile('[' + chr(0x2E80) + '-' + chr(0x2FDF) + ']')

LlmFn = Callable[[list[dict[str, str]]], str]

#: DashScope embedding 可重试的 HTTP 状态：超时 / 限流 / 服务端临时错误；其余 4xx 重试也没用。
_TRANSIENT_STATUS = (408, 425, 429, 500, 502, 503, 504)


class TransientError(RuntimeError):
    '''可重试的瞬时错误（限流、超时、5xx、网络抖动）；继承 RuntimeError，旧兜底分支无需改。'''


@dataclass
class RetryPolicy:
    '''瞬时失败的重试策略：最多 attempts 次尝试，第 n 次失败后等 base_delay * 2^(n-1) 秒，封顶 max_delay。

    sleep 可注入：自测传记录函数替代 time.sleep，离线零等待；上线默认 time.sleep。
    '''

    attempts: int = 3
    base_delay: float = 0.5
    max_delay: float = 4.0
    sleep: Callable[[float], None] = time.sleep

    def delay_for(self, failed_attempt: int) -> float:
        '''第 failed_attempt 次失败后该等几秒（从 1 开始计数）。'''
        return min(self.max_delay, self.base_delay * (2 ** max(0, failed_attempt - 1)))


def _retry_call(fn: Callable[[], Any], policy: RetryPolicy) -> Any:
    '''只对 TransientError 重试；别的异常（400/401、返回条数不符等）当场抛，不浪费次数。'''
    attempts = max(1, int(policy.attempts))
    for i in range(1, attempts + 1):
        try:
            return fn()
        except TransientError as exc:
            if i >= attempts:
                raise TransientError('重试 ' + str(attempts) + ' 次仍失败：' + str(exc)) from exc
            policy.sleep(policy.delay_for(i))
    raise AssertionError('unreachable')


# ---------------------------------------------------------------------------
# 一、文档切分
# ---------------------------------------------------------------------------
@dataclass
class Chunk:
    '''切分后的最小检索单元：编号、来源文档、文档内序号、正文、附加信息。'''

    chunk_id: str
    doc_id: str
    index: int
    text: str
    meta: dict[str, Any] = field(default_factory=dict)


def _normalize(text: str) -> str:
    '''统一换行符并去首尾空白。'''
    return (text or '').replace(chr(13) + NL, NL).replace(chr(13), NL).strip()


def _split_sections(normalized: str) -> list[tuple[str, str]]:
    '''按 Markdown 标题把正文切成 [(所属标题, 小节正文)]；无标题的文档（如 PDF）整体作为一节。

    小节边界是硬边界：标题行起、下一个标题行前止。切块不跨小节，避免「块首挂 A 小节
    标题、正文混进 B 小节」的错配（2026-12-19 修；旧实现整篇线性切块会跨节）。
    '''
    heads = [(m.start(), m.group(0).strip()) for m in _HEADING_RE.finditer(normalized)]
    if not heads:
        return [('', normalized)] if normalized.strip() else []
    sections: list[tuple[str, str]] = []
    pre = normalized[:heads[0][0]].strip()
    if pre:
        sections.append(('', pre))
    for i, (pos, title) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else len(normalized)
        sections.append((title, normalized[pos:end].strip()))
    return sections


def _chunk_span(span: str, heading: str, chunk_size: int, overlap: int) -> list[tuple[str, str]]:
    '''把单个小节的正文切成 [(正文, 小节标题)]：句末优先、重叠回退到行首，规则与原线性切块一致。'''
    breaks = [m.end() for m in _BREAK_RE.finditer(span)]
    pieces: list[tuple[str, str]] = []
    start, total = 0, len(span)
    while start < total:
        end = min(start + chunk_size, total)
        if end < total:
            floor = start + max(1, int(chunk_size * 0.6))  # 只在块长 60% 之后找句末，避免块过碎
            candidates = [b for b in breaks if floor <= b <= end]
            if candidates:
                end = max(candidates)
        body = span[start:end].strip()
        if body:
            pieces.append((body, heading))
        if end >= total:
            break
        prev_start = start
        start = max(start + 1, end - overlap)
        # 回退到行首，避免下一块从半截行开头（重叠变长几字符，换可读性）
        nl = span.rfind(NL, 0, start)
        if nl != -1 and start - nl <= 50 and nl + 1 > prev_start:
            start = nl + 1
        while start < total and span[start] in (' ', NL, chr(9)):
            start += 1
    return pieces


def chunk_text(text: str, chunk_size: int = 180, overlap: int = 60,
               doc_id: str = 'doc') -> list[Chunk]:
    '''按小节 + 字符长度切块：先在 Markdown 标题处硬切小节，小节内再按字符长度断句、重叠。

    小节内优先在句末断开，相邻块保留 overlap 字符重叠；续块块首补所属小节标题，避免
    只写「- 售价：¥329.00」却不知道是哪个产品。小节本身不超过 chunk_size 时整节成一块，
    不会被前后小节截胡；续块仍受 chunk_size 限制。无标题文档（PDF）退化为整篇线性切块。

    Raises:
        ValueError: chunk_size 非正，或 overlap 不在 [0, chunk_size) 区间。
    '''
    if chunk_size <= 0:
        raise ValueError('chunk_size 必须为正整数')
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError('overlap 必须满足 0 <= overlap < chunk_size')

    normalized = _normalize(text)
    if not normalized:
        return []

    pieces: list[tuple[str, str]] = []
    for heading, span in _split_sections(normalized):
        pieces.extend(_chunk_span(span, heading, chunk_size, overlap))

    out: list[Chunk] = []
    for i, (body, heading) in enumerate(pieces):
        first = body.split(NL, 1)[0]
        text_body = body if (not heading or first == heading) else heading + NL + body
        out.append(Chunk(doc_id + '#' + str(i), doc_id, i, text_body,
                         {'chars': len(body), 'heading': heading}))
    return out


# ---------------------------------------------------------------------------
# 二、Embedding
# ---------------------------------------------------------------------------
def _lex_features(text: str) -> list[str]:
    '''词面特征：英文/数字词 + 中文单字 + 中文双字；离线向量与重排共用。'''
    low = (text or '').lower()
    words = _WORD_RE.findall(low)
    chars = _CJK_RE.findall(low)
    grams = [chars[i] + chars[i + 1] for i in range(len(chars) - 1)]
    return words + chars + grams


@dataclass
class HashingEmbedder:
    '''离线稠密向量（hashing trick）：特征用 md5 映射到维度，摘要奇偶取 ±1 压碰撞偏置，
    最后 L2 归一化使余弦等价于点积。不需要训练、不依赖第三方库。'''

    dim: int = 256
    name: str = 'hashing-ngram-256'

    def embed(self, texts: list[str], kind: str = 'document') -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for feat in _lex_features(text):
            digest = hashlib.md5(feat.encode('utf-8')).digest()
            idx = int.from_bytes(digest[:4], 'big') % self.dim
            vec[idx] += 1.0 if digest[4] % 2 else -1.0
        norm = math.sqrt(sum(v * v for v in vec))
        return [v / norm for v in vec] if norm else vec


@dataclass
class DashScopeEmbedder:
    '''真实 embedding：DashScope（OpenAI 兼容模式）embeddings。密钥只从 .env 读。

    实测要点（2026-12-10 本机验证）：单次请求最多 10 条输入，超出返回 HTTP 400，
    因此 embed 内部按 max_batch 分批；dimensions=1024 与 text_type 均被接受。
    '''

    model: str = 'text-embedding-v3'
    dim: int = 1024
    name: str = 'dashscope-text-embedding-v3'
    max_batch: int = 10
    api_key: str = ''
    base_url: str = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    transport: Optional[Callable[..., Any]] = None

    def __post_init__(self) -> None:
        if not self.api_key:
            from chat_with_llm import load_env

            self.api_key = (load_env().get('DASHSCOPE_API_KEY') or '').strip()
        if not self.api_key:
            raise RuntimeError('缺少 DASHSCOPE_API_KEY：请写入 .env 后再启用真实 embedding')

    def _post_batch(self, batch: list[str], text_type: str) -> Any:
        '''发一批 embedding 请求：超时 / 网络错误 / 限流 / 5xx 归为 TransientError 交给重试，其余 4xx 直接抛。'''
        import httpx

        payload = {'model': self.model, 'input': batch, 'dimensions': self.dim,
                   'text_type': text_type}
        post = self.transport
        if post is None:
            post = httpx.post
        try:
            resp = post(self.base_url + '/embeddings',
                        headers={'Authorization': 'Bearer ' + self.api_key},
                        json=payload, timeout=45)
        except httpx.HTTPError as exc:
            raise TransientError('embedding 网络异常 ' + type(exc).__name__ + '：' + str(exc)) from exc
        if resp.status_code in _TRANSIENT_STATUS:
            raise TransientError('embedding 请求失败 HTTP ' + str(resp.status_code))
        if resp.status_code >= 400:
            raise RuntimeError('embedding 请求失败 HTTP ' + str(resp.status_code))
        return resp

    def embed(self, texts: list[str], kind: str = 'document') -> list[list[float]]:
        '''远程向量化；按批切分（兼容模式单次最多 10 条），瞬时错误按 retry 退避重试，条数不符抛 RuntimeError。'''
        if not texts:
            return []
        out: list[list[float]] = []
        text_type = 'query' if kind == 'query' else 'document'
        for i in range(0, len(texts), self.max_batch):
            batch = texts[i:i + self.max_batch]
            resp = _retry_call(lambda b=batch: self._post_batch(b, text_type), self.retry)
            rows = sorted(resp.json().get('data') or [], key=lambda r: r.get('index', 0))
            vectors = [row.get('embedding') or [] for row in rows]
            if len(vectors) != len(batch):
                raise RuntimeError('embedding 返回条数与输入不一致')
            out.extend(vectors)
        return out


def resolve_embedder(mode: str = 'auto') -> tuple[Any, str]:
    '''选向量化器，返回 (实例, 说明)。offline 离线；dashscope 缺密钥抛错；auto 有密钥走真实。'''
    if mode == 'offline':
        return HashingEmbedder(), '离线哈希向量（无外网依赖）'
    if mode == 'dashscope':
        return DashScopeEmbedder(), 'DashScope 真实 embedding'
    if mode != 'auto':
        raise ValueError('未知 embedding 模式：' + str(mode))
    try:
        return DashScopeEmbedder(), 'auto 命中 DashScope 真实 embedding'
    except RuntimeError as exc:
        return HashingEmbedder(), 'auto 降级离线哈希向量（' + str(exc) + '）'


# ---------------------------------------------------------------------------
# 三、向量库与召回
# ---------------------------------------------------------------------------
@dataclass
class Hit:
    '''一条检索结果：命中的块 + 得分。'''

    chunk: Chunk
    score: float


class VectorStore:
    '''最小向量库：列表 + 暴力余弦检索。小规模知识库够用；换 Chroma / FAISS 只改本类。'''

    def __init__(self, dim: Optional[int] = None) -> None:
        self.dim = dim
        self._items: list[tuple[Chunk, list[float]]] = []

    def __len__(self) -> int:
        return len(self._items)

    def add(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        '''批量入库，校验条数与维度一致。'''
        if len(chunks) != len(vectors):
            raise ValueError('块数 ' + str(len(chunks)) + ' 与向量数 ' + str(len(vectors)) + ' 不一致')
        for vec in vectors:
            if self.dim is None:
                self.dim = len(vec)
            if len(vec) != self.dim:
                raise ValueError('向量维度不一致：期望 ' + str(self.dim) + '，实际 ' + str(len(vec)))
        for chunk, vec in zip(chunks, vectors):
            self._items.append((chunk, [float(v) for v in vec]))

    def search(self, query_vector: list[float], top_k: int = 6) -> list[Hit]:
        '''余弦打分降序取前 top_k；空库或空向量返回空列表。'''
        if not self._items or not query_vector:
            return []
        q_norm = math.sqrt(sum(v * v for v in query_vector)) or 1.0
        scored = []
        for chunk, vec in self._items:
            dot = sum(a * b for a, b in zip(vec, query_vector))
            scored.append(Hit(chunk, round(dot / q_norm, 6)))
        scored.sort(key=lambda h: (-h.score, h.chunk.chunk_id))
        return scored[:max(1, int(top_k))]

    def doc_ids(self) -> list[str]:
        '''当前库里有块的文档 id（按首次出现顺序去重）。'''
        seen: list[str] = []
        for chunk, _vec in self._items:
            if chunk.doc_id not in seen:
                seen.append(chunk.doc_id)
        return seen

    def doc_chunk_count(self, doc_id: str) -> int:
        '''某篇文档当前的块数；不在库里返回 0。'''
        return sum(1 for chunk, _vec in self._items if chunk.doc_id == doc_id)

    def drop_doc(self, doc_id: str) -> int:
        '''删掉某篇文档的全部块与向量，返回删掉的条数（增量重建时先删旧再灌新）。'''
        before = len(self._items)
        self._items = [(c, v) for c, v in self._items if c.doc_id != doc_id]
        return before - len(self._items)

    def save(self, path: Path | str = DEFAULT_INDEX_PATH,
             meta: Optional[dict[str, Any]] = None) -> Path:
        '''块与向量落成 JSON（可读、可 diff）；meta 是给增量入库用的附带信息（切块参数、
        向量化器签名、各文档指纹），load 旧接口会忽略它，不破坏既有读法。'''
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload: dict[str, Any] = {'dim': self.dim, 'items': [
            {'chunk_id': c.chunk_id, 'doc_id': c.doc_id, 'index': c.index,
             'text': c.text, 'meta': c.meta, 'vector': v} for c, v in self._items]}
        if meta:
            payload['meta'] = meta
        target.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        return target

    @classmethod
    def load(cls, path: Path | str = DEFAULT_INDEX_PATH) -> 'VectorStore':
        '''读回 save 出来的 JSON 索引（只取块与向量，丢弃附带 meta）。'''
        store, _meta = cls.load_with_meta(path)
        return store

    @classmethod
    def load_with_meta(cls, path: Path | str = DEFAULT_INDEX_PATH) -> tuple['VectorStore', dict[str, Any]]:
        '''读回 save 的 JSON：返回 (向量库, 附带 meta)。旧文件没有 meta 字段时 meta 为空 dict。'''
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('items', []), list):
            raise ValueError('索引文件结构不对：缺少 items 列表')
        store = cls(data.get('dim'))
        for item in data.get('items') or []:
            store._items.append((Chunk(item['chunk_id'], item['doc_id'], int(item.get('index', 0)),
                                       item['text'], item.get('meta') or {}),
                                [float(v) for v in item.get('vector') or []]))
        meta = data.get('meta') if isinstance(data.get('meta'), dict) else {}
        return store, meta


# ---------------------------------------------------------------------------
# 四、重排与拼接
# ---------------------------------------------------------------------------
def _coverage(query: str, text: str) -> float:
    '''查询词面特征被文本覆盖的比例（0~1），作重排的字面项。'''
    q = set(_lex_features(query))
    if not q:
        return 0.0
    return len(q & set(_lex_features(text))) / float(len(q))


def rerank(query: str, hits: list[Hit], top_n: int = 3, alpha: float = 0.6) -> list[Hit]:
    '''score = alpha * 向量余弦 + (1 - alpha) * 查询覆盖度。

    alpha 调大更信向量（同义改写类问题），调小更信字面（型号、价格、专有名词类问题）。

    Raises:
        ValueError: alpha 超出 [0, 1]。
    '''
    if alpha < 0 or alpha > 1:
        raise ValueError('alpha 需在 0~1 之间')
    scored = [Hit(h.chunk, round(alpha * h.score + (1 - alpha) * _coverage(query, h.chunk.text), 6))
              for h in hits]
    scored.sort(key=lambda h: (-h.score, h.chunk.chunk_id))
    return scored[:max(1, int(top_n))]


def build_context(hits: list[Hit], max_chars: int = 600) -> tuple[str, list[dict[str, Any]]]:
    '''把重排后的块拼成带来源标注的上下文，总长不超过 max_chars；返回 (上下文, 引用列表)。'''
    blocks: list[str] = []
    citations: list[dict[str, Any]] = []
    used = 0
    for i, hit in enumerate(hits, 1):
        tag = '[' + str(i) + '] ' + hit.chunk.chunk_id
        sep = 2 if blocks else 0
        budget = max_chars - used - len(tag) - sep - 1
        if budget <= 30:
            break
        body = hit.chunk.text
        if len(body) > budget:
            # 截断后还要拼 '...'（3 字符），正文只能取 budget - 3。之前取 body[:budget] 再拼，
            # 总长会超预算最多 3 字符（预算 120 实测 123，2026-12-16 修）。
            body = body[:budget - 3].rstrip() + '...'
        blocks.append(tag + NL + body)
        citations.append({'id': i, 'chunk_id': hit.chunk.chunk_id,
                          'doc_id': hit.chunk.doc_id, 'score': hit.score})
        used += len(tag) + len(body) + sep + 1
    return (NL + NL).join(blocks), citations


# ---------------------------------------------------------------------------
# 五、索引与问答
# ---------------------------------------------------------------------------
@dataclass
class RagIndex:
    '''知识库索引：向量化器 + 向量库 + 各文档块数统计 + 备注。'''

    embedder: Any
    store: VectorStore
    docs: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


@dataclass
class RagAnswer:
    '''一次 RAG 问答的完整结果，便于断言与调试。'''

    query: str
    answer: str
    context: str
    citations: list[dict[str, Any]]
    retrieved: list[Hit]
    reranked: list[Hit]
    embedder: str
    notes: str = ''


def _doc_fingerprint(text: str) -> str:
    '''文档内容指纹：原文 UTF-8 的 sha256。正文改一个字指纹就变，只重建该篇。'''
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _embedder_signature(emb: Any) -> str:
    '''向量化器签名（名字 + 维度）：换了 embedding 模型，旧向量就不能复用。'''
    return str(getattr(emb, 'name', type(emb).__name__)) + '/' + str(getattr(emb, 'dim', ''))


def _incremental_blocker(old_meta: dict[str, Any], old_store: VectorStore, emb: Any,
                         chunk_size: int, overlap: int) -> str:
    '''旧索引能否跨轮复用：能复用返回空串，否则返回原因（用于退回全量重建并写备注）。'''
    if not isinstance(old_meta, dict) or 'fingerprints' not in old_meta:
        return '旧索引没有文档指纹（旧版本写的）'
    if old_meta.get('embedder') != _embedder_signature(emb):
        return '向量化器不同：旧 ' + str(old_meta.get('embedder')) + ' ≠ 新 ' + _embedder_signature(emb)
    if old_meta.get('chunker') != CHUNKER_VERSION:
        return ('切块规则版本不同：旧 ' + str(old_meta.get('chunker')) + ' ≠ 新 ' + CHUNKER_VERSION)
    if old_meta.get('chunk_size') != chunk_size or old_meta.get('overlap') != overlap:
        return ('切块参数不同：旧 ' + str(old_meta.get('chunk_size')) + '/' + str(old_meta.get('overlap'))
                + ' ≠ 新 ' + str(chunk_size) + '/' + str(overlap))
    dim = getattr(emb, 'dim', None)
    if len(old_store) and dim is not None and old_store.dim != dim:
        return '向量维度不同：旧 ' + str(old_store.dim) + ' ≠ 新 ' + str(dim)
    return ''


def build_index(documents: dict[str, str], embedder: Any = None, chunk_size: int = 180,
                overlap: int = 60, index_path: Optional[Path | str] = None,
                incremental: bool = False) -> RagIndex:
    '''切分 + 向量化 + 建库；embedder 为 None 时用离线 HashingEmbedder，给 index_path 则落盘。

    incremental=True 且 index_path 指向可读旧索引时走增量（2026-12-17 加）：按文档指纹比对，
    没变的文档沿用旧块与旧向量、不重复调 embedding；变了的文档先删旧块再重embed；
    新文档只 embed 自己；documents 里已经没有的文档从库里移除。
    旧索引缺失 / 损坏 / 切块参数或向量化器不一致时退回全量重建，原因写进 notes，不静默。
    落盘时把切块参数、向量化器签名、各文档指纹写进 JSON 的 meta，下一次增量才有依据。
    '''
    emb = embedder or HashingEmbedder()
    target = Path(index_path) if index_path else None
    notes: list[str] = []
    store = VectorStore()
    docs: dict[str, int] = {}
    fingerprints = {doc_id: _doc_fingerprint(text) for doc_id, text in documents.items()}
    reused: list[str] = []
    rebuilt: list[str] = []

    if incremental and target is not None:
        old_store: Optional[VectorStore] = None
        old_meta: dict[str, Any] = {}
        if target.exists():
            try:
                old_store, old_meta = VectorStore.load_with_meta(target)
            except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
                notes.append('旧索引无法读取（' + type(exc).__name__ + '），退回全量重建')
        if old_store is not None:
            blocker = _incremental_blocker(old_meta, old_store, emb, chunk_size, overlap)
            if blocker:
                notes.append(blocker + '，退回全量重建')
            else:
                store = old_store
                old_fp = old_meta.get('fingerprints') or {}
                old_ids = store.doc_ids()
                removed = [doc_id for doc_id in old_ids if doc_id not in documents]
                for doc_id in removed:
                    store.drop_doc(doc_id)
                for doc_id, text in documents.items():
                    if doc_id in old_ids and old_fp.get(doc_id) == fingerprints[doc_id]:
                        reused.append(doc_id)
                        docs[doc_id] = store.doc_chunk_count(doc_id)
                        continue
                    store.drop_doc(doc_id)
                    doc_chunks = chunk_text(text, chunk_size=chunk_size, overlap=overlap, doc_id=doc_id)
                    if doc_chunks:
                        store.add(doc_chunks, emb.embed([c.text for c in doc_chunks], 'document'))
                    docs[doc_id] = len(doc_chunks)
                    rebuilt.append(doc_id)
                notes.append('增量索引：复用 ' + str(len(reused)) + ' 篇，重建 ' + str(len(rebuilt))
                             + ' 篇，移除 ' + str(len(removed)) + ' 篇')
    if not docs:
        # 全量路径（未开增量 / 没有旧索引 / 旧索引不可复用）
        chunks: list[Chunk] = []
        for doc_id, text in documents.items():
            doc_chunks = chunk_text(text, chunk_size=chunk_size, overlap=overlap, doc_id=doc_id)
            docs[doc_id] = len(doc_chunks)
            chunks.extend(doc_chunks)
        if chunks:
            store.add(chunks, emb.embed([c.text for c in chunks], 'document'))

    index = RagIndex(emb, store, docs, notes)
    if target is not None:
        meta = {'embedder': _embedder_signature(emb), 'chunk_size': chunk_size,
                'overlap': overlap, 'chunker': CHUNKER_VERSION, 'fingerprints': fingerprints}
        store.save(target, meta=meta)
    return index


def retrieve(index: RagIndex, query: str, top_k: int = 6, top_n: int = 3,
             alpha: float = 0.6) -> tuple[list[Hit], list[Hit]]:
    '''召回 + 重排，返回 (原始候选, 重排后保留项)。'''
    q = (query or '').strip()
    if not q or len(index.store) == 0:
        return [], []
    raw = index.store.search(index.embedder.embed([q], 'query')[0], top_k=top_k)
    return raw, rerank(q, raw, top_n=top_n, alpha=alpha)


def _default_llm(messages: list[dict[str, str]]) -> str:
    '''默认 LLM：调既有 LLM 层；函数内懒加载，import 本模块不读 .env。'''
    from chat_with_llm import chat_completion

    return chat_completion(messages, temperature=0.2)


RAG_SYSTEM_PROMPT = ('你是产品知识库问答助手。只依据【检索资料】回答，资料里没写的内容'
                     '明确回答“资料里没有相关信息”，不要编造；回答末尾用 [编号] 标注引用来源。')


def answer_with_rag(index: RagIndex, query: str, llm: Optional[LlmFn] = None, top_k: int = 6,
                    top_n: int = 3, max_chars: int = 600) -> RagAnswer:
    '''召回 → 重排 → 拼接 → 交给 LLM；空召回直接兜底不调 LLM，检索或 LLM 异常都回可读话术，不整轮抛错。'''
    q = (query or '').strip()
    try:
        raw, hits = retrieve(index, q, top_k=top_k, top_n=top_n)
    except Exception as exc:  # noqa: BLE001 - 向量化/检索失败（重试用尽后）降级，不打断调用方
        return RagAnswer(q, '【检索暂时不可用】' + type(exc).__name__ + '：' + str(exc)
                         + '；本次未调用 LLM，请稍后重试。', '', [], [], [],
                         getattr(index.embedder, 'name', ''), '检索失败降级：未调用 LLM')
    context, citations = build_context(hits, max_chars=max_chars)
    if not hits:
        return RagAnswer(q, '未检索到相关资料，无法回答该问题。', '', [], raw, [],
                         index.embedder.name, '空召回：未调用 LLM，避免无依据编造')

    call_llm = llm or _default_llm
    messages = [
        {'role': 'system', 'content': RAG_SYSTEM_PROMPT},
        {'role': 'user', 'content': '【检索资料】' + NL + context + NL + NL + '【问题】' + q},
    ]
    try:
        answer = (call_llm(messages) or '').strip()
    except Exception as exc:  # noqa: BLE001 - 兜底成可读话术，不打断调用方
        answer = '【LLM 暂时不可用】' + type(exc).__name__ + '；以下为检索到的原始资料：' + NL + context
    if not answer:
        answer = '【空回复】模型未返回内容；以下为检索到的原始资料：' + NL + context
    return RagAnswer(q, answer, context, citations, raw, hits, index.embedder.name)


# ---------------------------------------------------------------------------
# 六、文档载入（含 PDF）
# ---------------------------------------------------------------------------
def _normalize_pdf_text(text: str) -> str:
    '''把 PDF 文本层里的康熙部首还原成对应汉字，其余字符一律不动。

    不做整段 NFKC：NFKC 会顺带把全角标点改成半角，切块断句规则和已量化的基线都会跟着漂，
    而这里只需要修部首这一件事。实测（2026-12-14，chromium 打印 2 页中文 PDF）
    未处理时 1238 个字符里有 109 个部首字符，处理后再无残留。
    '''
    if not text:
        return text
    return _CJK_RADICAL_RE.sub(lambda m: unicodedata.normalize('NFKC', m.group()), text)


def load_document(path: Path | str) -> str:
    '''读取知识库文档：.md / .txt 直读；.pdf 走可选 pypdf，并把文本层的康熙部首归一化回汉字。

    Raises:
        FileNotFoundError: 文件不存在。
        ValueError: 后缀不受支持。
        RuntimeError: 解析 PDF 但未安装 pypdf。
    '''
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError('文件不存在：' + str(target))
    suffix = target.suffix.lower()
    if suffix in ('.md', '.txt'):
        return target.read_text(encoding='utf-8')
    if suffix == '.pdf':
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            alt = target.with_suffix('.md')
            hint = '；同目录有 ' + alt.name + '，可改用该文本语料' if alt.exists() else ''
            raise RuntimeError('未安装 pypdf，无法解析 PDF：' + str(target) + hint) from exc
        reader = PdfReader(str(target))
        raw = NL.join((page.extract_text() or '') for page in reader.pages)
        return _normalize_pdf_text(raw)
    raise ValueError('不支持的文档类型：' + suffix)


def load_core_docs() -> dict[str, str]:
    '''按 CORE_DOCS 显式载入自测基线语料；缺文件直接抛，不静默跳过。'''
    return {name: load_document(KNOWLEDGE_DIR / name) for name in CORE_DOCS}


def load_knowledge_base(directory: Path | str = KNOWLEDGE_DIR) -> tuple[dict[str, str], list[str]]:
    '''批量载入知识库目录，单文件失败只记录不中断；返回 (文档字典, 跳过说明)。'''
    docs: dict[str, str] = {}
    skipped: list[str] = []
    for path in sorted(Path(directory).glob('*')):
        if path.suffix.lower() not in _DOC_SUFFIXES:
            continue
        try:
            docs[path.name] = load_document(path)
        except Exception as exc:  # noqa: BLE001 - 单文件失败不影响其余
            skipped.append(path.name + ' → ' + str(exc))
    return docs, skipped


# ---------------------------------------------------------------------------
# 七、入口
# ---------------------------------------------------------------------------
def ask_cli(question: str) -> int:
    '''真实路径入口：载入知识库目录建库后回答一个问题，打印命中块与答案。'''
    docs, skipped = load_knowledge_base()
    for item in skipped:
        print('跳过：' + item)
    index = build_index(docs)
    print('知识库：' + str(len(docs)) + ' 篇 / ' + str(len(index.store)) + ' 块 / ' + index.embedder.name)
    result = answer_with_rag(index, question)
    for hit in result.reranked:
        print('命中 ' + hit.chunk.chunk_id + ' score=' + str(hit.score))
    print('--- 回答 ---')
    print(result.answer)
    return 0


def main() -> int:
    print('=== RAG 检索链路离线自测（切分 → 建库 → 召回 → 重排 → 拼接 → 问答）===')
    guide = load_document(KNOWLEDGE_DIR / 'agent-guide.md')
    catalog = load_document(KNOWLEDGE_DIR / 'product-catalog.md')

    # 1 切分：按小节硬切（每块只含一个标题行、不跨节），序号连续，正文长度受限，
    # 小节内重叠生效，续块补所属小节标题
    chunks = chunk_text(guide, chunk_size=180, overlap=60, doc_id='agent-guide')
    plain = chunk_text(guide, chunk_size=180, overlap=0, doc_id='agent-guide')
    assert chunks, '切分不应为空'
    assert [c.index for c in chunks] == list(range(len(chunks))), '块序号应从 0 连续'
    assert all(c.chunk_id == 'agent-guide#' + str(i) for i, c in enumerate(chunks)), 'chunk_id 应为 文档#序号'
    assert max(c.meta['chars'] for c in chunks) <= 180, '单块正文不应超过 chunk_size'
    assert all(sum(1 for line in c.text.split(NL) if line.startswith('#')) <= 1 for c in chunks), '每块至多一个标题行，不应跨小节'
    assert all(c.meta['heading'] and c.text.startswith(c.meta['heading']) for c in chunks), '每块应以所属小节标题开头'
    assert sum(c.meta['chars'] for c in plain) <= len(_normalize(guide)), '无重叠时正文总字数不应超过原文'
    small = chunk_text(guide, chunk_size=120, overlap=40, doc_id='agent-guide')
    assert len(small) > len(chunks), 'chunk_size 调小应切出更多块'
    assert sum(c.meta['chars'] for c in small) > len(_normalize(guide)), '小节内切多块时重叠应生效'
    assert all(c.text.startswith(c.meta['heading']) for c in small), '续块应补所属小节标题'
    print('[1] 切分 ' + str(len(chunks)) + ' 块（小节硬切，均为单节整块；chunk_size=120 时 ' + str(len(small))
          + ' 块），正文上限 180，小节内重叠与标题补全生效')

    # 2 建库 + 维度校验 + 空库检索
    documents = {'agent-guide.md': guide, 'product-catalog.md': catalog}
    index = build_index(documents)
    assert index.embedder.dim == 256, '默认离线向量应为 256 维'
    assert len(index.store) == len(chunks) + len(chunk_text(catalog, doc_id='product-catalog.md')), '入库条数应等于各文档块数之和'
    broken = VectorStore()
    one = chunk_text('甲乙丙', doc_id='t')[:1]
    broken.add(one, [[0.1, 0.2]])
    try:
        broken.add(one, [[0.1, 0.2, 0.3]])
        raise AssertionError('维度不一致应抛 ValueError')
    except ValueError:
        pass
    assert VectorStore().search([0.1, 0.2]) == [], '空库检索应返回空列表'
    print('[2] 建库 ' + str(len(index.store)) + ' 条 / 维度 ' + str(index.store.dim) + '，维度校验与空库检索已拦截')

    # 3 召回：语义最近块落在记忆章节
    raw, hits = retrieve(index, '短期记忆和长期记忆有什么区别', top_k=6, top_n=3)
    assert hits, '应召回到块'
    assert '短期记忆' in hits[0].chunk.text, 'top1 应落在记忆章节'
    print('[3] 召回候选 ' + str(len(raw)) + ' 条，top1=' + hits[0].chunk.chunk_id + ' score=' + str(hits[0].score))

    # 4 重排：字面覆盖能把「向量近但跑题」压下去
    off = Hit(Chunk('off#0', 'off', 0, '向量很近但完全跑题的一段'), 0.90)
    on = Hit(Chunk('on#0', 'on', 0, '机械键盘 K87 用于办公打字'), 0.45)
    q_calc = '机械键盘 办公'
    assert rerank(q_calc, [off, on], top_n=2, alpha=0.6)[0].chunk.chunk_id == 'on#0', '覆盖度加权应让精确块上浮'
    assert rerank(q_calc, [off, on], top_n=2, alpha=1.0)[0].chunk.chunk_id == 'off#0', 'alpha=1 时只看向量分'
    print('[4] 重排生效：alpha=0.6 → on#0 置顶；alpha=1 → 纯向量 off#0 置顶')

    # 5 拼接：来源标注 + 预算裁剪
    context, citations = build_context(hits, max_chars=200)
    assert context.startswith('[1]'), '拼接应带 [编号] 来源标注'
    assert len(context) <= 200, '拼接总长不应超过 max_chars'
    assert citations and citations[0]['id'] == 1, '引用列表应与编号对应'
    print('[5] 拼接 ' + str(len(context)) + ' 字符（预算 200），引用 ' + str(len(citations)) + ' 条')

    # 6 端到端：假 LLM 收到检索资料，答案与引用回填
    seen: dict[str, Any] = {}

    def fake_llm(messages: list[dict[str, str]]) -> str:
        seen['messages'] = messages
        return '机械键盘 K87 87 键紧凑布局，适合办公打字 [1]'

    answer = answer_with_rag(index, '哪款键盘适合办公', llm=fake_llm, max_chars=400)
    assert seen.get('messages'), '应调用 LLM'
    assert '只依据' in seen['messages'][0]['content'], 'system 提示应约束只依据资料'
    assert '[1]' in seen['messages'][1]['content'], 'user 提示应含带编号的检索资料'
    assert any('键盘' in h.chunk.text for h in answer.reranked), '应命中键盘相关块'
    assert answer.citations and answer.answer.startswith('机械键盘'), '答案与引用应回填'
    print('[6] 端到端：上下文 ' + str(len(answer.context)) + ' 字符，引用 ' + str(len(answer.citations)) + ' 条，答案已回填')

    # 7 空召回兜底：不调 LLM、不编造
    calls = {'n': 0}

    def should_not_call(messages: list[dict[str, str]]) -> str:
        calls['n'] += 1
        return '不应被调用'

    blank = answer_with_rag(build_index({}), '键盘多少钱', llm=should_not_call)
    assert calls['n'] == 0, '空召回不应调用 LLM'
    assert '未检索到' in blank.answer, '空召回应给明确兜底话术'
    print('[7] 空召回兜底：LLM 调用 0 次，回答「未检索到相关资料」')

    # 8 索引持久化往返
    tmp_index = Path('/tmp/rag_index_selftest.json')
    index.store.save(tmp_index)
    reloaded = VectorStore.load(tmp_index)
    assert len(reloaded) == len(index.store), '落盘往返条数应一致'
    assert reloaded.dim == index.store.dim, '落盘往返维度应一致'
    query_vec = index.embedder.embed(['短期记忆'], 'query')[0]
    assert reloaded.search(query_vec, 1)[0].chunk.chunk_id == index.store.search(query_vec, 1)[0].chunk.chunk_id, '往返后检索结果应一致'
    print('[8] 索引持久化：JSON 往返 ' + str(len(reloaded)) + ' 条一致')

    # 9 文档载入：md 可读、缺失抛 FileNotFoundError；PDF 分装了 pypdf 与没装两条路径
    assert 'Agent' in guide and '机械键盘' in catalog, '两份语料应读到正文'
    try:
        load_document(KNOWLEDGE_DIR / 'not-exist.pdf')
        raise AssertionError('不存在的文件应抛 FileNotFoundError')
    except FileNotFoundError:
        pass
    dummy_pdf = Path('/tmp/rag_dummy_selftest.pdf')
    dummy_pdf.write_bytes(b'%PDF-1.4 dummy')
    if importlib.util.find_spec('pypdf') is not None:
        try:
            load_document(dummy_pdf)
        except RuntimeError as exc:
            raise AssertionError('装了 pypdf 却报「未安装」：' + str(exc))
        except Exception as exc:  # noqa: BLE001 - 坏文件的具体异常类型由 pypdf 决定
            assert not isinstance(exc, FileNotFoundError), '坏 PDF 不应抛 FileNotFoundError'
        else:
            raise AssertionError('损坏的 PDF 应抛异常，不该静默返回')
        real_pdf = KNOWLEDGE_DIR / 'after-sales-handbook.pdf'
        if real_pdf.exists():
            pdf_text = load_document(real_pdf)
            assert '支架' in pdf_text and '质保' in pdf_text, 'PDF 语料应提取出可用中文'
            assert not _CJK_RADICAL_RE.search(pdf_text), 'PDF 文本层不应残留康熙部首'
            pdf_state = '真实 PDF ' + str(len(pdf_text)) + ' 字符、部首已归一化'
        else:
            pdf_state = '样本 PDF 未生成（先跑 scripts/make_pdf_corpus.py）'
        print('[9] 文档载入：md/txt 直读，缺失与坏 PDF 均抛出异常；' + pdf_state)
    else:
        try:
            load_document(dummy_pdf)
            raise AssertionError('未装 pypdf 时应抛 RuntimeError')
        except RuntimeError as exc:
            assert 'pypdf' in str(exc), 'RuntimeError 应提示缺 pypdf'
        print('[9] 文档载入：md/txt 直读；未装 pypdf 时坏 PDF 抛 RuntimeError')

    # 10 Embedder 选择：offline 恒定可用；dashscope 按 .env 有无密钥二选一（有则返回实例，无则报错）
    offline, note = resolve_embedder('offline')
    assert isinstance(offline, HashingEmbedder) and '离线' in note, 'offline 模式应返回离线向量化器'
    try:
        dash, dash_note = resolve_embedder('dashscope')
        assert isinstance(dash, DashScopeEmbedder), 'dashscope 模式应返回 DashScopeEmbedder'
        dash_state = '有密钥，返回真实 embedding：' + dash.model
    except RuntimeError as exc:
        assert 'DASHSCOPE_API_KEY' in str(exc), '缺密钥提示应指明 DASHSCOPE_API_KEY'
        dash_state = '无密钥，按要求抛 RuntimeError'
    print('[10] Embedder 选择：offline 可用；dashscope ' + dash_state)

    # 11 带 meta 的索引文件：save 写 meta、load 旧接口仍能读、load_with_meta 拿得到；
    # 旧格式（没有 meta 字段）读出来 meta 是空 dict，不破坏既有索引文件。
    tmp_meta = Path('/tmp/rag_index_meta_selftest.json')
    index.store.save(tmp_meta, meta={'hello': 'meta', 'n': 1})
    plain_reload = VectorStore.load(tmp_meta)
    with_meta, got_meta = VectorStore.load_with_meta(tmp_meta)
    assert len(plain_reload) == len(index.store) and got_meta == {'hello': 'meta', 'n': 1}, '带 meta 的索引应可往返'
    raw_payload = json.loads(tmp_meta.read_text(encoding='utf-8'))
    raw_payload.pop('meta', None)
    legacy = Path('/tmp/rag_index_legacy_selftest.json')
    legacy.write_text(json.dumps(raw_payload, ensure_ascii=False), encoding='utf-8')
    legacy_store, legacy_meta = VectorStore.load_with_meta(legacy)
    assert len(legacy_store) == len(index.store) and legacy_meta == {}, '无 meta 的旧索引应读出空 meta'
    print('[11] 索引 meta：带 meta 往返一致，旧格式无 meta 仍可读（meta={}）')

    # 12 增量入库：指纹不变零次 embedding；改一篇只重embed该篇；删文档即移除；
    # 产物与全量重建逐块一致（chunk_id / 正文 / 向量 / 检索结果都对得上）。
    class CountingEmbedder(HashingEmbedder):
        def __init__(self) -> None:
            super().__init__()
            self.batches = 0
            self.texts = 0

        def embed(self, texts: list[str], kind: str = 'document') -> list[list[float]]:
            self.batches += 1
            self.texts += len(texts)
            return super().embed(texts, kind)

    inc_path = Path('/tmp/rag_index_inc_selftest.json')
    if inc_path.exists():
        inc_path.unlink()
    e1 = CountingEmbedder()
    first = build_index(documents, embedder=e1, index_path=inc_path, incremental=True)
    assert e1.batches == 1 and e1.texts == len(first.store), '首建没有旧索引，应全量 embed 一次'
    e2 = CountingEmbedder()
    second = build_index(documents, embedder=e2, index_path=inc_path, incremental=True)
    assert e2.texts == 0, '文档都没变时增量构建不应调用 embedding，实际 ' + str(e2.texts)
    assert any('复用 2 篇，重建 0 篇，移除 0 篇' in n for n in second.notes), second.notes
    assert [c.chunk_id for c, _ in second.store._items] == [c.chunk_id for c, _ in first.store._items], '零变更应逐块一致'

    catalog2 = catalog + NL + '## 便携支架 Z1' + NL + '便携支架 Z1，售价 ¥99.00，折叠后可放进外套口袋。'
    changed = {'agent-guide.md': guide, 'product-catalog.md': catalog2}
    e3 = CountingEmbedder()
    third = build_index(changed, embedder=e3, index_path=inc_path, incremental=True)
    full_changed = build_index(changed)
    assert e3.batches == 1, '只改一篇时只应 embed 一次'
    assert e3.texts == third.docs['product-catalog.md'], '只重embed改动那篇的块，实际 ' + str(e3.texts)
    assert third.docs['agent-guide.md'] == first.docs['agent-guide.md'], '未改的文档块数应沿用旧值'
    assert [c.chunk_id for c, _ in third.store._items] == [c.chunk_id for c, _ in full_changed.store._items], '增量应与全量重建逐块一致'
    assert [v for _, v in third.store._items] == [v for _, v in full_changed.store._items], '增量复用/重算的向量应与全量重建一致'
    assert any('复用 1 篇，重建 1 篇，移除 0 篇' in n for n in third.notes), third.notes

    e4 = CountingEmbedder()
    shrunk = build_index({'product-catalog.md': catalog2}, embedder=e4, index_path=inc_path, incremental=True)
    assert e4.texts == 0, '删一篇后剩下的文档没变，也不应重embed'
    assert shrunk.store.doc_ids() == ['product-catalog.md'], '删掉的文档应从索引移除'
    assert len(shrunk.store) == len(build_index({'product-catalog.md': catalog2}).store), '删文档后条数应与全量一致'
    assert any('移除 1 篇' in n for n in shrunk.notes), shrunk.notes
    print('[12] 增量入库：零变更 embed 0 次；改 1 篇只 embed ' + str(e3.texts) + ' 块；删 1 篇移除生效，均与全量重建一致')

    # 13 增量退回全量：切块参数变了 / 向量化器换了 / 旧索引是旧切块规则切的，旧向量不能复用，
    # 要明确退回并写原因。
    e5 = CountingEmbedder()
    resized = build_index({'product-catalog.md': catalog2}, embedder=e5, index_path=inc_path,
                          chunk_size=120, overlap=40, incremental=True)
    assert e5.texts == len(resized.store), '切块参数变了应全量重建'
    assert any('切块参数不同' in n and '退回全量重建' in n for n in resized.notes), resized.notes
    e6 = CountingEmbedder()
    e6.name = 'another-embedder-256'
    switched = build_index({'product-catalog.md': catalog2}, embedder=e6, index_path=inc_path, incremental=True)
    assert e6.texts == len(switched.store), '向量化器换了应全量重建'
    assert any('向量化器不同' in n and '退回全量重建' in n for n in switched.notes), switched.notes
    legacy_chunker = Path('/tmp/rag_index_oldchunker_selftest.json')
    e8 = CountingEmbedder()
    build_index({'product-catalog.md': catalog2}, embedder=e8, index_path=legacy_chunker)
    payload_old = json.loads(legacy_chunker.read_text(encoding='utf-8'))
    payload_old['meta'].pop('chunker', None)
    legacy_chunker.write_text(json.dumps(payload_old, ensure_ascii=False), encoding='utf-8')
    e9 = CountingEmbedder()
    rechunked = build_index({'product-catalog.md': catalog2}, embedder=e9, index_path=legacy_chunker,
                            incremental=True)
    assert e9.texts == len(rechunked.store), '旧切块规则切出的索引应退回全量重建'
    assert any('切块规则版本不同' in n and '退回全量重建' in n for n in rechunked.notes), rechunked.notes
    assert len(rechunked.store) == len(build_index({'product-catalog.md': catalog2}).store), '退回全量后条数应与全量一致'
    corrupt = Path('/tmp/rag_index_corrupt_selftest.json')
    corrupt.write_text('{not json', encoding='utf-8')
    e7 = CountingEmbedder()
    recovered = build_index({'product-catalog.md': catalog2}, embedder=e7, index_path=corrupt, incremental=True)
    assert e7.texts == len(recovered.store), '坏索引应退回全量重建'
    assert any('无法读取' in n for n in recovered.notes), recovered.notes
    assert len(recovered.store) == len(build_index({'product-catalog.md': catalog2}).store), '退回全量后结果应完整'
    print('[13] 增量兜底：切块参数变 / 换向量化器 / 旧切块规则 / 索引损坏 四种情况均退回全量重建并写明原因')

    # 14 失败重试退避：embedding 遇 429/5xx/超时按 0.5s→1.0s 退避重试（用注入的 sleep 记录，离线零等待），
    # 400 不重试；三次用尽不再空等；检索阶段失败降级为可读话术且不调 LLM。
    import httpx

    class FakeResp:
        def __init__(self, status: int) -> None:
            self.status_code = status

        def json(self) -> dict[str, Any]:
            return {'data': [{'index': 0, 'embedding': [0.1, 0.2]}]}

    slept: list[float] = []
    seq = [FakeResp(429), FakeResp(503), FakeResp(200)]
    flaky = {'n': 0}

    def flaky_post(url: str, **kwargs: Any) -> Any:
        flaky['n'] += 1
        return seq[flaky['n'] - 1]

    emb_flaky = DashScopeEmbedder(api_key='test', retry=RetryPolicy(sleep=slept.append), transport=flaky_post)
    assert emb_flaky.embed(['你好'], 'query') == [[0.1, 0.2]], '两次瞬时失败后第三次应成功'
    assert flaky['n'] == 3 and slept == [0.5, 1.0], '应尝试 3 次并按 0.5s、1.0s 退避，实际 ' + str(slept)

    slept.clear()
    bad = {'n': 0}

    def bad_post(url: str, **kwargs: Any) -> Any:
        bad['n'] += 1
        return FakeResp(400)

    emb_bad = DashScopeEmbedder(api_key='test', retry=RetryPolicy(sleep=slept.append), transport=bad_post)
    try:
        emb_bad.embed(['你好'])
        raise AssertionError('HTTP 400 应抛 RuntimeError')
    except RuntimeError as exc:
        assert not isinstance(exc, TransientError), '400 是永久错误，不应归为可重试'
    assert bad['n'] == 1 and slept == [], '400 不应重试也不应等待'

    slept.clear()
    down = {'n': 0}

    def down_post(url: str, **kwargs: Any) -> Any:
        down['n'] += 1
        return FakeResp(429)

    emb_down = DashScopeEmbedder(api_key='test', retry=RetryPolicy(sleep=slept.append), transport=down_post)
    try:
        emb_down.embed(['你好'])
        raise AssertionError('持续 429 应在重试用尽后抛错')
    except RuntimeError as exc:
        assert isinstance(exc, TransientError) and '重试 3 次仍失败' in str(exc), str(exc)
    assert down['n'] == 3 and slept == [0.5, 1.0], '三次用尽只等两次，末次失败后不再空等'

    slept.clear()
    slow = {'n': 0}

    def slow_post(url: str, **kwargs: Any) -> Any:
        slow['n'] += 1
        if slow['n'] == 1:
            raise httpx.ReadTimeout('timed out')
        return FakeResp(200)

    emb_slow = DashScopeEmbedder(api_key='test', retry=RetryPolicy(sleep=slept.append), transport=slow_post)
    assert emb_slow.embed(['你好']) == [[0.1, 0.2]] and slow['n'] == 2 and slept == [0.5], '读超时应重试一次后成功'

    class DownEmbedder(HashingEmbedder):
        def embed(self, texts: list[str], kind: str = 'document') -> list[list[float]]:
            raise TransientError('embedding 请求失败 HTTP 429')

    llm_calls = {'n': 0}

    def llm_forbidden(messages: list[dict[str, str]]) -> str:
        llm_calls['n'] += 1
        return '不应被调用'

    down_index = RagIndex(DownEmbedder(), index.store, index.docs)
    degraded = answer_with_rag(down_index, '哪款键盘适合办公', llm=llm_forbidden)
    assert degraded.answer.startswith('【检索暂时不可用】') and llm_calls['n'] == 0, '检索失败应回可读话术且不调 LLM'
    assert degraded.citations == [] and degraded.notes.startswith('检索失败降级'), degraded.notes
    ok_again = answer_with_rag(index, '哪款键盘适合办公', llm=lambda m: '正常回答 [1]')
    assert ok_again.answer == '正常回答 [1]', '降级后正常路径应不受影响'
    print('[14] 重试退避：429/503 后第三次成功（等 0.5s、1.0s）；400 重试 0 次；429 连败 3 次用尽即抛；超时重试 1 次成功；检索失败降级不调 LLM')

    print('=== RAG 自测通过：切分 + 建库 + 召回 + 重排 + 拼接 + 端到端问答 + 空召回兜底 + 增量入库 + 失败重试退避 ===')
    return 0


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == '--ask':
        raise SystemExit(ask_cli(' '.join(sys.argv[2:])))
    raise SystemExit(main())
