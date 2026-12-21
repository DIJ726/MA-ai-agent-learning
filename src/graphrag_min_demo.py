'''
GraphRAG 最小对照实现（第 6 周周六）

目标不是复刻微软 GraphRAG（那套要 LLM 抽实体 + Leiden 社区检测 + 社区摘要，离线跑不动），
而是用同一份知识库把「传统 RAG」与「图增强 RAG」摆在一起，让差异可测量、可断言：

    传统 RAG：query -> 向量召回 top_k -> 拼上下文
    图增强：  query -> 向量召回 + 实体链接 -> 图邻域扩展 -> 补回被结构隔开的块 -> 重排

为什么本项目需要它：product-catalog.md 里「产品块」写名字和价格，「售后块」写质保政策，
两者之间没有任何字面重叠。问「显示器支架保修几个月」时，向量检索把「USB 扩展坞」块排第一
（它含「显示器」却与保修无关），真正的售后块排在很后面。图把「产品 - 属于 -> 类别 ->
受制于 -> 政策」连起来后，两跳之内就能把售后块拉回上下文。

设计取舍：
- 抽取不用 LLM（离线无密钥，且要可复跑）：从 Markdown 小节标题抽产品，从售后段落抽类别与政策，
  从「设备 + 现象：处理方案」这种行抽故障。这是规则抽取，覆盖窄但有确定性；
  换成 LLM 抽取只需替换 extract_*。
- 图只存实体与关系，块归属记在实体上（Entity.chunk_ids），检索仍以「块」为最终上下文单元。
- 不碰 rag_retriever 的 VectorStore 内部结构，自己持有块与向量，并显式断言与既有实现一致。

运行：
    python graphrag_min_demo.py           # 23 组离线自测
    python graphrag_min_demo.py --compare # 打印若干问题的两路检索结果对照
'''

from __future__ import annotations

import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from rag_retriever import (CORE_DOCS, KNOWLEDGE_DIR, Chunk, HashingEmbedder,
                          Hit, NL, build_context, chunk_text, load_core_docs,
                          load_document, load_knowledge_base)

# ---------------------------------------------------------------------------
# 零、常量
# ---------------------------------------------------------------------------
#: 重排权重：向量余弦 / 查询覆盖度 / 图邻近度。三者和为 1 便于解释每一项贡献。
ALPHA_VECTOR = 0.45
GAMMA_COVERAGE = 0.25
BETA_GRAPH = 0.30

#: 默认跳数。1 跳只到「类别」，拿不到政策；2 跳才到「质保 N 个月」。自测 #11 固定这一点。
DEFAULT_HOPS = 2

#: 够不够格回答的分数下限。2026-12-19 分节切块后在全量 33 块上复测：能链上实体的真问题
#: top1 0.30~0.71（低端是「换新政策」0.304），与商品无关的问题最高 0.295（「怎么开电子专票」），
#: 0.30 仍落在缝里但缝隙很窄（0.295 对 0.304）；无实体可链的「质保多久 / 顺丰几天到 / 发票怎么开」
#: 退回纯向量后 0.284~0.294，会被阈值挡下——这是已知边界，不是回归。
#: 注意这是本项目三分项口径下的经验值，换语料或换权重都要重新量。
MIN_SCORE = 0.30

#: 产品名 -> 类别基名的推断词。名字含该词就归属该类别；政策段里没有对应类别时不建边。
KIND_HINTS = ('键盘', '鼠标', '扩展坞', '支架', '内胆包')

#: 不适合当产品实体的小节标题（目录 / 售后段落本身）。
SKIP_HEADINGS = ('产品知识库', '售后与配送说明', 'Agent 入门知识库')

#: 「N 个月」「N 天」：只认紧贴量词的那组数字。旧实现把一行里所有数字 join 起来，
#: 于是「7 天无理由退货…15 天质量问题换新」被抽成「8715天质量问题换新」——图里编出
#: 知识库没有的政策。这里改成只取量词前那一组，编号见自测 [16]。
#: 字符类写成 [0-9] 而不是简写转义、空白写成空格加星号：源码里一个反斜杠都不留，
#: 走连接器推文件时不必手写二次转义（12/14 曾被这一层转义坑过）。
_MONTH_RE = re.compile('([0-9]+) *个月')
_DAY_RE = re.compile('([0-9]+) *天')
#: 政策句内部的分隔：逗号、分号。顿号不能切，它是「键盘类、鼠标类 12 个月」的类别列表分隔。
_CLAUSE_SEP = '，；'
_CATEGORY_SEP = '、/／'
#: 故障行冒号前短语的长度上限。超了就不当「设备 + 现象」，宁可漏抽。
MAX_SYMPTOM_LEN = 14

#: 「全品类」范围实体的名字。语料里写「全品类支持 7 天质量问题换新」，意思是这条政策适用于
#: 所有类别。建图时把这条覆盖面关系显式成「各类别 belongs_to 全品类」的边 —— 依据是原文
#: 的「全品类」三个字，不是猜的；否则换新政策只挂在全品类上，问「K87 能换新吗」时
#: 从键盘类根本走不到它（自测 [21]）。
ALL_SCOPE = '全品类'

#: 政策意图词：(政策关键词, 查询同义词)。查询命中右侧任一词 → 视为在问左侧关键词对应的政策。
#: 只列图上真的建了政策的类别：退货 / 运费 / 发票在语料里有文字，但没抽成政策实体，
#: 列进来只会命中空集，所以不列。
POLICY_INTENTS = (
    ('质保', ('质保', '保修', '保固')),
    ('换新', ('换新',)),
)


# ---------------------------------------------------------------------------
# 一、图的数据结构
# ---------------------------------------------------------------------------
@dataclass
class Entity:
    '''图中的一个实体：产品 / 类别 / 政策 / 故障。chunk_ids 是它在知识库里出现的块。

    aliases 存「同一实体的另一种叫法」：故障实体的现象短语（「USB 扩展坞掉盘」的「掉盘」）
    靠它命中，否则用户把设备名写短一点就链不上。
    '''

    name: str
    kind: str
    chunk_ids: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)

    def add_chunk(self, chunk_id: str) -> None:
        if chunk_id and chunk_id not in self.chunk_ids:
            self.chunk_ids.append(chunk_id)

    def add_alias(self, alias: str) -> None:
        '''登记别名。与正名相同、或为空串时不登记，免得自测里出现重复命中。'''
        alias = (alias or '').strip()
        if alias and alias != self.name and alias not in self.aliases:
            self.aliases.append(alias)


@dataclass
class Relation:
    '''一条有向关系。weight 预留给 LLM 抽取时的置信度，规则抽取恒为 1.0。'''

    head: str
    tail: str
    label: str
    weight: float = 1.0


@dataclass
class KnowledgeGraph:
    '''实体表 + 关系表 + 邻接表。邻接表在建边时同步维护，避免每次遍历都扫全表。'''

    entities: dict[str, Entity] = field(default_factory=dict)
    relations: list[Relation] = field(default_factory=list)
    adj: dict[str, list[tuple[str, str]]] = field(default_factory=dict)

    def add_entity(self, name: str, kind: str) -> Entity:
        if name not in self.entities:
            self.entities[name] = Entity(name, kind)
            self.adj[name] = []
        return self.entities[name]

    def add_relation(self, head: str, tail: str, label: str,
                     weight: float = 1.0) -> None:
        '''有向边 head -> tail。两端实体不存在时抛 ValueError（建图顺序错要早暴露）。'''
        if head not in self.entities:
            raise ValueError('关系头实体不存在：' + head)
        if tail not in self.entities:
            raise ValueError('关系尾实体不存在：' + tail)
        self.relations.append(Relation(head, tail, label, weight))
        self.adj[head].append((label, tail))

    def neighbors(self, name: str, hops: int = DEFAULT_HOPS) -> dict[str, tuple[int, list[str]]]:
        '''广度优先取邻域，返回 {实体名: (跳数, 路径)}；seed 自身跳数为 0、路径为空。

        Raises:
            ValueError: hops 为负。
        '''
        if hops < 0:
            raise ValueError('hops 不能为负')
        if name not in self.entities:
            return {}
        reach: dict[str, tuple[int, list[str]]] = {name: (0, [])}
        frontier = [name]
        for depth in range(1, hops + 1):
            nxt: list[str] = []
            for node in frontier:
                for label, other in self.adj.get(node, []):
                    if other in reach:
                        continue
                    reach[other] = (depth, reach[node][1] + [node + ' -' + label + '-> ' + other])
                    nxt.append(other)
            if not nxt:
                break
            frontier = nxt
        return reach

    def stats(self) -> dict[str, int]:
        kinds: dict[str, int] = {}
        for entity in self.entities.values():
            kinds[entity.kind] = kinds.get(entity.kind, 0) + 1
        return {'entities': len(self.entities), 'relations': len(self.relations),
                'products': kinds.get('product', 0), 'categories': kinds.get('category', 0),
                'policies': kinds.get('policy', 0), 'faults': kinds.get('fault', 0)}


# ---------------------------------------------------------------------------
# 二、规则抽取建图
# ---------------------------------------------------------------------------
def _heading_title(chunk: Chunk) -> str:
    '''把块的小节标题剥成纯标题文本（去掉 # 前缀）；无标题返回空串。'''
    heading = (chunk.meta.get('heading') or '').strip()
    return heading.lstrip('#').strip()


def extract_products(chunks: list[Chunk]) -> dict[str, list[str]]:
    '''按小节标题抽产品实体，返回 {产品名: [块 id]}。'''
    products: dict[str, list[str]] = {}
    for chunk in chunks:
        title = _heading_title(chunk)
        if not title:
            continue
        if any(skip in title for skip in SKIP_HEADINGS):
            continue
        products.setdefault(title, []).append(chunk.chunk_id)
    return products


def infer_category(product_name: str) -> str:
    '''从产品名推断类别基名：含「支架」归「支架类」，都不含返回空串。'''
    for hint in KIND_HINTS:
        if hint in product_name:
            base = hint if hint != '内胆包' else '包'
            return base + '类'
    return ''


def _clean_bullet(line: str) -> str:
    '''去掉列表符号与首尾空白；不是正文行（空行、标题行）返回空串。'''
    body = line.strip().lstrip(' -*>').strip()
    if not body or body.startswith('#') or body.startswith('|'):
        return ''
    return body


def _category_tokens(prefix: str) -> list[str]:
    '''从政策句的数字前的半截里取类别名。

    两种真实写法都要吃下：
        「键盘 / 鼠标类质保 12 个月」        -> 类别在前、质保在后
        「质保期按品类划分：键盘类、鼠标类 12 个月」 -> 描述前缀 + 冒号 + 类别列表
    含数字的片段一律丢掉（「单价低于 100 元」这种）——类别名里不该有数字。
    '''
    text = prefix.strip()
    if text.endswith('质保'):
        text = text[:-2]
    for colon in ('：', ':'):
        if colon in text:
            text = text.rsplit(colon, 1)[1]
            break
    tokens: list[str] = []
    for raw in re.split('[' + _CATEGORY_SEP + ']', text):
        token = raw.strip()
        if not token or any(ch.isdigit() for ch in token):
            continue
        if not token.endswith('类'):
            token = token + '类'
        if len(token) <= 8 and token not in tokens:
            tokens.append(token)
    return tokens


def _parse_policy_clause(clause: str) -> list[tuple[str, str]]:
    '''解析一个政策小句，返回 [(类别, 政策名)]；解析不出返回空列表。

    只认两种句式：`<类别列表> 质保/... N 个月` 与 `... N 天质量问题换新`。
    抽不出来就不入图 —— 图一旦编出数据里没有的边，后面所有检索结论都不可信。
    '''
    if '换新' in clause:
        head = clause.split('换新', 1)[0]
        days = _DAY_RE.findall(head)
        if not days:
            return []
        return [('全品类', days[-1] + '天质量问题换新')]
    month = _MONTH_RE.search(clause)
    if not month:
        return []
    categories = _category_tokens(clause[:month.start()])
    # 政策名统一带「质保」前缀：「扩展坞类、支架类 6 个月」这句本身没有「质保」二字
    # （写在前一句「质保期按品类划分：」里），不带前缀的话图里会出现一个叫「6个月」的实体。
    return [(category, '质保' + month.group(1) + '个月') for category in categories]


def extract_policies(chunks: list[Chunk]) -> list[tuple[str, str, str]]:
    '''从售后段落抽 (类别名, 政策名, 块 id)。

    先按「，；」切成小句再逐个解析，不做整行匹配：PDF 里一条句子里挤着
    「… 7 天无理由退货 … 15 天质量问题换新」，整行匹配必然串号（旧实现抽出过 8715 天）。

    返回形如 [('键盘类', '质保12个月', 'product-catalog.md#10'), ...]。
    '''
    found: list[tuple[str, str, str]] = []
    for chunk in chunks:
        if '质保' not in chunk.text and '换新' not in chunk.text:
            continue
        for line in chunk.text.split(NL):
            body = _clean_bullet(line)
            if not body:
                continue
            for clause in re.split('[' + _CLAUSE_SEP + ']', body):
                for category, policy in _parse_policy_clause(clause.strip()):
                    found.append((category, policy, chunk.chunk_id))
    return found


def extract_faults(chunks: list[Chunk],
                   products: dict[str, Any]) -> tuple[list[tuple[str, str, str, str]], list[str]]:
    '''从「设备 + 现象：处理方案」这种行抽故障，返回 ([(故障名, 归属产品, 现象, 块 id)], 备注)。

    为什么不靠小节标题定位「常见故障速查」：PDF 段落没有 heading 元数据（提取出的文本层
    里标题和正文一样是普通行），靠标题定位会整段漏抽。改成「以已知产品名开头 + 冒号前是
    一句短语」这种形状判定，对 md 与 PDF 一视同仁。

    归属到产品而不是类别：故障现象是型号相关的（K87 连击、M2 断连），挂到类别层会让
    「扩展坞类质保多久」这类政策问题把故障块一起拉进上下文。归属不到产品的行只计数，不逐条刷备注
    —— 知识库里含冒号的说明行（「售价：¥329.00」「标准快递：…」）本来就多，逐条记会把备注冲成噪声。
    '''
    names = sorted(products, key=len, reverse=True)
    faults: list[tuple[str, str, str, str]] = []
    notes: list[str] = []
    skipped = 0
    for chunk in chunks:
        for line in chunk.text.split(NL):
            body = _clean_bullet(line)
            if '：' not in body:
                continue
            head, tail = body.split('：', 1)
            head, tail = head.strip(), tail.strip()
            device = next((name for name in names if head.startswith(name)), '')
            symptom = head[len(device):].strip() if device else ''
            if not device:
                skipped += 1
                continue
            if not symptom or len(symptom) > MAX_SYMPTOM_LEN or any(ch.isdigit() for ch in symptom):
                continue
            if not tail:
                continue
            faults.append((head, device, symptom, chunk.chunk_id))
    if skipped:
        notes.append('另有 ' + str(skipped) + ' 行含冒号但不以已知产品开头，未当故障入图')
    return faults, notes


def build_graph(chunks: list[Chunk]) -> tuple[KnowledgeGraph, list[str]]:
    '''建图主流程，返回 (图, 备注)。备注记录「哪些产品没连上政策」这类可观测信息。'''
    graph = KnowledgeGraph()
    notes: list[str] = []
    products = extract_products(chunks)
    # 不是所有小节标题都是商品：agent-guide.md 的「1. 什么是 Agent」也是标题。
    # 判据只用「名字里有没有商品类别词」，推断不出来的标题一律不当产品 —— 宁少不错。
    kept: dict[str, str] = {}
    for name in products:
        base = infer_category(name)
        if not base:
            notes.append('标题「' + name + '」推断不出商品类别，不作产品实体')
            continue
        entity = graph.add_entity(name, 'product')
        for chunk_id in products[name]:
            entity.add_chunk(chunk_id)
        kept[name] = base

    for category, policy, chunk_id in extract_policies(chunks):
        cat = graph.add_entity(category, 'category')
        cat.add_chunk(chunk_id)
        pol = graph.add_entity(policy, 'policy')
        pol.add_chunk(chunk_id)
        if not any(r.head == category and r.tail == policy for r in graph.relations):
            graph.add_relation(category, policy, 'has_policy')

    for name, base in kept.items():
        if base not in graph.entities:
            graph.entities.setdefault(base, Entity(base, 'category'))
            graph.adj.setdefault(base, [])
            notes.append('类别「' + base + '」仅由产品推断，政策段未提及，无 has_policy 边')
        graph.add_relation(name, base, 'belongs_to')

    # 「全品类」覆盖所有类别：给每个类别补一条 belongs_to 全品类 的边，换新政策才可达。
    # 放在 kept 循环之后：此时由政策段抽出的类别、由产品推断的类别都已存在。
    if ALL_SCOPE in graph.entities:
        for name in list(graph.entities):
            entity = graph.entities[name]
            if entity.kind != 'category' or name == ALL_SCOPE:
                continue
            graph.add_relation(name, ALL_SCOPE, 'belongs_to')

    # 故障实体放最后建：它要挂到已存在的产品实体上，add_relation 才有头尾可查。
    # 只拿 kept（真被当成产品的标题）去匹配设备名，避免 agent-guide 的小节标题被当设备。
    faults, fault_notes = extract_faults(chunks, kept)
    notes.extend(fault_notes)
    for fault_name, device, symptom, chunk_id in faults:
        entity = graph.add_entity(fault_name, 'fault')
        entity.add_chunk(chunk_id)
        entity.add_alias(symptom)
        # 切块有 60 字重叠，同一故障行会落进相邻两块，关系会重复建 —— 关系和块分开去重。
        if not any(r.head == fault_name and r.tail == device for r in graph.relations):
            graph.add_relation(fault_name, device, 'belongs_to')
    return graph, notes


# ---------------------------------------------------------------------------
# 三、检索：传统 RAG 与图增强
# ---------------------------------------------------------------------------
@dataclass
class GraphIndex:
    '''图 + 块 + 向量。块与向量自己持有，便于在图扩展时给新增块打分。'''

    graph: KnowledgeGraph
    chunks: list[Chunk]
    vectors: list[list[float]]
    embedder: Any
    notes: list[str] = field(default_factory=list)

    @property
    def chunk_map(self) -> dict[str, Chunk]:
        return {c.chunk_id: c for c in self.chunks}


def _cos(a: list[float], b: list[float]) -> float:
    if not a or not b:
        return 0.0
    na = math.sqrt(sum(v * v for v in a)) or 1.0
    nb = math.sqrt(sum(v * v for v in b)) or 1.0
    return sum(x * y for x, y in zip(a, b)) / (na * nb)


def _coverage(query: str, text: str) -> float:
    '''查询特征被文本覆盖的比例。与 rag_retriever 同口径（英文数字词 + 中文单双字）。'''
    from rag_retriever import _lex_features

    q = set(_lex_features(query))
    if not q:
        return 0.0
    return len(q & set(_lex_features(text))) / float(len(q))


def build_graph_index(documents: dict[str, str], embedder: Any = None,
                      chunk_size: int = 180, overlap: int = 60) -> GraphIndex:
    '''切块（与 rag_retriever.build_index 同参数）+ 建图 + 向量化。'''
    emb = embedder or HashingEmbedder()
    chunks: list[Chunk] = []
    for doc_id, text in documents.items():
        chunks.extend(chunk_text(text, chunk_size=chunk_size, overlap=overlap, doc_id=doc_id))
    vectors = emb.embed([c.text for c in chunks], 'document') if chunks else []
    graph, notes = build_graph(chunks)
    return GraphIndex(graph, chunks, vectors, emb, notes)


def naive_retrieve(index: GraphIndex, query: str, top_k: int = 6,
                   top_n: int = 3) -> list[Hit]:
    '''传统 RAG：纯向量 top_k 再按「余弦 + 覆盖度」重排 top_n。'''
    q = (query or '').strip()
    if not q or not index.chunks:
        return []
    qvec = index.embedder.embed([q], 'query')[0]
    scored = [Hit(c, round(_cos(vec, qvec), 6)) for c, vec in zip(index.chunks, index.vectors)]
    scored.sort(key=lambda h: (-h.score, h.chunk.chunk_id))
    raw = scored[:max(1, int(top_k))]
    ranked = [Hit(h.chunk, round(ALPHA_VECTOR / (ALPHA_VECTOR + GAMMA_COVERAGE) * h.score
                                + GAMMA_COVERAGE / (ALPHA_VECTOR + GAMMA_COVERAGE)
                                * _coverage(q, h.chunk.text), 6)) for h in raw]
    ranked.sort(key=lambda h: (-h.score, h.chunk.chunk_id))
    return ranked[:max(1, int(top_n))]


def _squash(text: str) -> str:
    '''去掉所有空白并转小写，用于「USB 扩展坞掉盘」与「USB扩展坞掉盘」这类写法差异。'''
    return ''.join((text or '').split()).lower()


def link_entities(query: str, graph: KnowledgeGraph) -> list[str]:
    '''实体链接：实体名、别名、型号 token（含字母数字）、去掉「类」的类别名，命中即算。

    只做完整 token 匹配、不做子串模糊匹配 —— 「K9」不应命中「机械键盘 K87」，
    宁可漏链也不能错链，错链会把无关块拉进上下文。
    型号 token 必须含字母或数字：否则「机械键盘」这种泛指词会把它名下所有型号都连进来，
    问「机械键盘 K9」就会错链到 K87。
    故障实体不做 token 拆分：它的名字里带「USB」这种片段，拆出来会把所有 USB 问题都链上它。
    长的名字优先，避免「支架类」先于「显示器支架」被命中导致路径变浅。
    比较前对两边都去空白（_squash）：用户写「USB扩展坞掉盘」不带空格也要能链上。
    '''
    if not (query or '').strip():
        return []
    q = _squash(query)
    hits: list[str] = []
    for name in sorted(graph.entities, key=len, reverse=True):
        entity = graph.entities[name]
        aliases = [name] + list(entity.aliases)
        if entity.kind != 'fault':
            for tok in name.replace('/', ' ').split():
                if len(tok) >= 2 and any(ch.isascii() and ch.isalnum() for ch in tok):
                    aliases.append(tok)
        if entity.kind == 'category' and name.endswith('类'):
            aliases.append(name[:-1])
        for alias in aliases:
            if _squash(alias) in q:
                hits.append(name)
                break
    return hits


def graph_expand(graph: KnowledgeGraph, seeds: list[str],
                 hops: int = DEFAULT_HOPS) -> dict[str, tuple[int, list[str]]]:
    '''多 seed 邻域合并，同一实体取最近跳数与其对应路径。

    belongs_to 边方向是「产品 -> 类别」，只顺着走时类别种子到不了旗下产品，产品块拿不到
    邻近度加分（问「内胆包怎么选尺寸」只链到「包类」，干净的「## 笔记本内胆包」块反而
    低于政策的 PDF 块，2026-12-19 实测 0.222 对 0.257）。这里对类别种子补一步
    「类别 -> 成员产品」的逆向成员展开（记 1 跳），其余关系仍按有向走。
    '''
    merged: dict[str, tuple[int, list[str]]] = {}
    for seed in seeds:
        for name, (dist, path) in graph.neighbors(seed, hops=hops).items():
            if name not in merged or dist < merged[name][0]:
                merged[name] = (dist, path)
    for seed in seeds:
        entity = graph.entities.get(seed)
        if not entity or entity.kind != 'category':
            continue
        for rel in graph.relations:
            if (rel.label == 'belongs_to' and rel.tail == seed
                    and graph.entities[rel.head].kind == 'product'):
                if rel.head not in merged or merged[rel.head][0] > 1:
                    merged[rel.head] = (1, [rel.head + ' -belongs_to-> ' + seed])
    return merged


def policy_intents(query: str) -> list[str]:
    '''查询命中的政策关键词（按 POLICY_INTENTS 顺序）；没命中返回空列表。'''
    q = query or ''
    return [key for key, words in POLICY_INTENTS if any(word in q for word in words)]


def _join_path(path: list[str]) -> str:
    '''把邻域路径（形如 A -belongs_to-> B、B -has_policy-> C 的两段）接成一条链式文本。'''
    text = ''
    for item in path:
        parts = item.partition(' ')
        text = item if not text else text + ' ' + parts[2]
    return text


def policy_facts(graph: KnowledgeGraph, reach: dict[str, tuple[int, list[str]]],
                 intents: list[str]) -> list[str]:
    '''把邻域里与查询意图匹配的政策实体，转成「图路径 + 依据块」的事实行。

    只挑名字里含意图关键词的政策实体（问质保只给质保 N 个月，问换新只给 N 天质量问题换新）；
    图里没有对应政策时返回空列表，不拿别的政策硬凑。无实体可链时 reach 为空，同样返回空。
    '''
    if not intents or not reach:
        return []
    rows: list[tuple[int, str]] = []
    for name, (dist, path) in reach.items():
        entity = graph.entities[name]
        if entity.kind != 'policy' or not any(key in name for key in intents):
            continue
        source = entity.chunk_ids[0] if entity.chunk_ids else '无出处块'
        rows.append((dist, _join_path(path) + '（依据块 ' + source + '）'))
    rows.sort()
    return [text for _dist, text in rows]


def graph_retrieve(index: GraphIndex, query: str, top_k: int = 6, top_n: int = 3,
                   hops: int = DEFAULT_HOPS) -> tuple[list[Hit], dict[str, Any]]:
    '''图增强检索：向量候选 ∪ 邻域实体的块，统一按三分项打分后取 top_n。

    返回 (结果, 诊断信息)。诊断信息含命中实体、扩展到的实体与路径、政策意图、图路径事实、
    是否退回纯向量。
    '''
    q = (query or '').strip()
    diag: dict[str, Any] = {'seeds': [], 'expanded': {}, 'fallback': '', 'candidates': 0,
                            'intents': [], 'facts': []}
    if not q or not index.chunks:
        diag['fallback'] = 'empty_query_or_index'
        return [], diag
    qvec = index.embedder.embed([q], 'query')[0]
    base = {c.chunk_id: _cos(vec, qvec) for c, vec in zip(index.chunks, index.vectors)}
    raw = sorted(base.items(), key=lambda kv: (-kv[1], kv[0]))

    seeds = link_entities(q, index.graph)
    diag['seeds'] = seeds
    diag['intents'] = policy_intents(q)
    reach = graph_expand(index.graph, seeds, hops=hops) if seeds else {}
    diag['expanded'] = {name: {'hops': dist, 'path': path} for name, (dist, path) in reach.items()}
    diag['facts'] = policy_facts(index.graph, reach, diag['intents'])
    if not seeds:
        diag['fallback'] = 'no_entity_linked'
        return naive_retrieve(index, q, top_k=top_k, top_n=top_n), diag

    chunk_map = index.chunk_map
    pool: dict[str, float] = dict(raw[:max(1, int(top_k) * 3)])
    prox: dict[str, float] = {}
    for name, (dist, _path) in reach.items():
        # 类别实体只是路由节点（「键盘类」本身不是答案），它的块不给邻近度加分。
        # 否则问「哪款键盘适合办公打字」时，挂靠类别的那几个政策块会靠 prox 抢到 top1 ——
        # 实测过这条：加了 PDF 政策段之后该问题 top1 从产品块退到政策块，见自测 [19]。
        if index.graph.entities[name].kind == 'category':
            continue
        for chunk_id in index.graph.entities[name].chunk_ids:
            if chunk_id in chunk_map:
                pool.setdefault(chunk_id, base.get(chunk_id, 0.0))
                prox[chunk_id] = max(prox.get(chunk_id, 0.0), 1.0 / (1.0 + dist))
    diag['candidates'] = len(pool)

    scored: list[Hit] = []
    for chunk_id, cos in pool.items():
        chunk = chunk_map[chunk_id]
        score = (ALPHA_VECTOR * cos + GAMMA_COVERAGE * _coverage(q, chunk.text)
                 + BETA_GRAPH * prox.get(chunk_id, 0.0))
        scored.append(Hit(chunk, round(score, 6)))
    scored.sort(key=lambda h: (-h.score, h.chunk.chunk_id))
    return scored[:max(1, int(top_n))], diag


# ---------------------------------------------------------------------------
# 四、全局问答：类别摘要（对应 GraphRAG 的 community summary）
# ---------------------------------------------------------------------------
def category_summary(index: GraphIndex, category: str) -> str:
    '''把一个类别下「有哪些产品 + 受什么政策约束」拼成一段摘要，用于 global 类问题。

    GraphRAG 的全局检索靠预生成的社区摘要；这里落成按需生成，避免维护摘要缓存。
    '''
    graph = index.graph
    if category not in graph.entities:
        return ''
    chunk_map = index.chunk_map
    members = [r.head for r in graph.relations
               if r.tail == category and r.label == 'belongs_to']
    policies = [r.tail for r in graph.relations
                if r.head == category and r.label == 'has_policy']
    lines = ['类别：' + category]
    if members:
        lines.append('成员：' + '、'.join(sorted(members)))
    else:
        lines.append('成员：无（本类别无产品挂靠）')
    lines.append('政策：' + ('、'.join(sorted(policies)) if policies else '未登记'))
    for chunk_id in graph.entities[category].chunk_ids[:1]:
        # 政策块可能横跨两小节（如 #10 前半是内胆包选购提示、后半才是售后说明），
        # 直接取块首会把无关行当依据，所以按政策关键词挑行：必须含「质保」且带数字，
        # 否则 PDF 里「三、质保与维修」这种小节标题行会先被挑中（标题在小节首行）。
        for line in chunk_map[chunk_id].text.split(NL):
            text = line.strip()
            if '质保' in text and any(ch.isdigit() for ch in text) and not text.startswith('#'):
                lines.append('依据（' + chunk_id + '）：' + text[:90])
                break
    return NL.join(lines)


# ---------------------------------------------------------------------------
# 五、入口
# ---------------------------------------------------------------------------
def _default_llm(messages: list[dict[str, str]]) -> str:
    '''默认 LLM：懒加载既有 LLM 层，import 本模块不读 .env。'''
    from chat_with_llm import chat_completion

    return chat_completion(messages, temperature=0.2)


def graph_answer(index: GraphIndex, query: str, llm: Optional[Callable] = None,
                 top_k: int = 6, top_n: int = 3, hops: int = DEFAULT_HOPS,
                 max_chars: int = 600, min_score: float = MIN_SCORE) -> dict[str, Any]:
    '''图增强问答。空召回 / 低于阈值不调 LLM；LLM 抛错 / 空串都退成带原始资料的说明。

    阈值放在问答层而不是检索层：检索永远该给出候选（便于调参、便于看分数），
    「够不够格答」是业务判断，和 prompt 一起才构成一次回答。
    '''
    hits, diag = graph_retrieve(index, query, top_k=top_k, top_n=top_n, hops=hops)
    kept = [h for h in hits if h.score >= min_score]
    diag['raw_top_score'] = hits[0].score if hits else 0.0
    diag['min_score'] = min_score
    if not kept:
        return {'answer': '未检索到相关资料，无法回答。', 'context': '', 'citations': [],
                'hits': kept, 'diag': diag, 'llm_calls': 0, 'note': 'no_hit'}
    facts = diag.get('facts') or []
    if facts:
        # 图路径事实放在块之前：它是图直接给出的结论（例如「扩展坞类 -has_policy-> 质保6个月」），
        # 块则是出处与细节。事实块占用的字符要从 max_chars 里扣掉，保证总长不超预算。
        facts_block = '【图关系事实】' + NL + NL.join(facts)
        inner = max_chars - len(facts_block) - 2
        body, citations = build_context(kept, max_chars=inner) if inner > 0 else ('', [])
        context = facts_block + (NL + NL + body if body else '')
    else:
        context, citations = build_context(kept, max_chars=max_chars)
    system = ('你是客服助手。只依据【检索资料】回答，资料没写就说没有，不要编。' + NL
              + '回答末尾用 [编号] 标注依据。')
    user = '【检索资料】' + NL + context + NL + NL + '【问题】' + query
    messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]
    try:
        answer = (llm or _default_llm)(messages)
    except Exception as exc:
        return {'answer': '【LLM 暂时不可用】' + type(exc).__name__ + NL + '原始检索资料：' + NL
                + context, 'context': context, 'citations': citations, 'hits': hits,
                'diag': diag, 'llm_calls': 1, 'note': 'llm_error'}
    if not (answer or '').strip():
        return {'answer': '【空回复】' + NL + '原始检索资料：' + NL + context, 'context': context,
                'citations': citations, 'hits': hits, 'diag': diag, 'llm_calls': 1,
                'note': 'empty_llm'}
    return {'answer': answer, 'context': context, 'citations': citations, 'hits': hits,
            'diag': diag, 'llm_calls': 1, 'note': 'ok'}


COMPARE_QUERIES = (
    '显示器支架保修几个月',
    'K87 键盘坏了能换新吗',
    '耳机支架质保多久',
    '无线鼠标 M2 的质保是多久',
)


def print_compare(index: GraphIndex) -> None:
    '''两路检索对照，用于人工核对差异。'''
    print('块数 ' + str(len(index.chunks)) + ' 图 ' + str(index.graph.stats()) + ' 备注 ' + str(index.notes))
    for query in COMPARE_QUERIES:
        naive = naive_retrieve(index, query, top_n=3)
        graph, diag = graph_retrieve(index, query, top_n=3)
        print(NL + '问题：' + query)
        print('  命中实体：' + ('、'.join(diag['seeds']) or '无') + '  候选 ' + str(diag['candidates']))
        print('  传统 RAG：' + ' | '.join('%.3f %s' % (h.score, h.chunk.chunk_id) for h in naive))
        print('  图增强  ：' + ' | '.join('%.3f %s' % (h.score, h.chunk.chunk_id) for h in graph))
        for name, info in diag['expanded'].items():
            if info['hops'] >= 2 and info['path']:
                print('     ' + str(info['hops']) + ' 跳：' + info['path'][-1])
    print(NL + '类别摘要：')
    print(category_summary(index, '支架类'))


def main() -> int:
    if '--compare' in sys.argv:
        docs, skipped = load_knowledge_base()
        index = build_graph_index(docs)
        print_compare(index)
        print('skipped ' + str(skipped))
        return 0

    # 自测固定用 CORE_DOCS 两份 md：图建在分节切块后的 16 块上（2026-12-19 前是线性切块的
    # 22 块），断言才有确定含义。
    # 目录里多一份 PDF 就让 top1 换人，那是语料变化，不是代码回归。
    docs = load_core_docs()
    index = build_graph_index(docs)

    # [1] 建图规模
    stats = index.graph.stats()
    print('[1] 图 ' + str(stats) + ' 块 ' + str(len(index.chunks)))
    assert stats['products'] == 6, '产品实体应为 6 个'
    assert stats['categories'] >= 3, '类别实体至少 3 个'
    assert stats['policies'] >= 2, '政策实体至少 2 个'

    # [2] 关键边存在，且方向正确
    assert ('机械键盘 K87', '键盘类', 'belongs_to') in [
        (r.head, r.tail, r.label) for r in index.graph.relations], 'K87 应属于键盘类'
    assert ('支架类', '质保6个月', 'has_policy') in [
        (r.head, r.tail, r.label) for r in index.graph.relations], '支架类应有质保政策'

    # [3] 未连上政策的产品要留备注，不能静默
    notes_text = ' '.join(index.notes)
    print('[3] 备注：' + (notes_text or '无'))
    assert '扩展坞类' in notes_text, '扩展坞类无政策应在备注里说明'

    # [4] 块与向量一致性：本模块自持的余弦排序应与 rag_retriever.VectorStore 一致
    from rag_retriever import build_index

    baseline = build_index(docs)
    qvec = index.embedder.embed(['显示器支架保修几个月'], 'query')[0]
    mine = sorted([(_cos(v, qvec), c.chunk_id) for c, v in zip(index.chunks, index.vectors)],
                  key=lambda t: (-t[0], t[1]))
    theirs = [(h.score, h.chunk.chunk_id) for h in baseline.store.search(qvec, top_k=len(baseline.store))]
    assert [c for _, c in mine[:6]] == [c for _, c in theirs[:6]], '余弦顺序应与 VectorStore 一致'
    print('[4] 与 VectorStore 一致，前 3 名 ' + str([c for _, c in mine[:3]]))

    # [5] 实体链接：完整名优先，类别可裸名命中
    seeds = link_entities('显示器支架保修几个月', index.graph)
    print('[5] 链接「显示器支架保修几个月」-> ' + str(seeds))
    assert '显示器支架' in seeds, '应链接到具体产品'

    # [6] 不做子串模糊：K9 不应命中 K87
    assert '机械键盘 K87' not in link_entities('机械键盘 K9 怎么样', index.graph), 'K9 不应命中 K87'
    print('[6] K9 未误命中 K87')

    # [7] 多跳必要性：1 跳到类别，2 跳才到政策
    one = index.graph.neighbors('显示器支架', hops=1)
    two = index.graph.neighbors('显示器支架', hops=2)
    print('[7] 1 跳 ' + str(list(one)) + ' / 2 跳 ' + str(list(two)))
    assert '支架类' in one and '质保6个月' not in one, '1 跳不应到政策'
    assert '质保6个月' in two, '2 跳应到政策'
    assert two['质保6个月'][0] == 2, '政策跳数应为 2'
    assert two['质保6个月'][1], '多跳应留路径'

    # [8] 图增强加分：传统 RAG 的 top1 已是正确的「显示器支架」产品块（2026-12-19 分节切块后
    # 修复了原先 top1 错到扩展坞块的问题），图增强把它的分数从 0.359 抬到 0.551；
    # 售后政策块（pdf#5 / pdf#6）也进入 top3。
    naive = naive_retrieve(index, '显示器支架保修几个月', top_n=3)
    graph, diag = graph_retrieve(index, '显示器支架保修几个月', top_n=3)
    print('[8] 传统 ' + str([h.chunk.chunk_id for h in naive]) + ' / 图增强 '
          + str([h.chunk.chunk_id for h in graph]))
    assert naive[0].chunk.chunk_id == 'product-catalog.md#4', '传统 RAG top1 应是显示器支架产品块'
    ids = [h.chunk.chunk_id for h in graph]
    assert ids[0] == 'product-catalog.md#4', '图增强 top1 仍应是显示器支架产品块'
    assert graph[0].score > naive[0].score, '图增强应抬高正确产品块的分'
    assert 'product-catalog.md#7' in ids, '图增强应带回售后块'

    # [9] 换新类问题：切块修复后传统 top1 是 K87 产品块；图增强把分数抬上去并带出售后块
    # （键盘类 belongs_to 全品类 → 15天质量问题换新）。
    naive9 = naive_retrieve(index, 'K87 键盘坏了能换新吗', top_n=3)
    graph9, diag9 = graph_retrieve(index, 'K87 键盘坏了能换新吗', top_n=3)
    ids9 = [h.chunk.chunk_id for h in graph9]
    print('[9] 传统 ' + str([h.chunk.chunk_id for h in naive9]) + ' / 图增强 ' + str(ids9))
    assert naive9[0].chunk.chunk_id == 'product-catalog.md#1', '传统 RAG top1 应是 K87 产品块'
    assert 'product-catalog.md#7' in ids9, '图增强应带回售后块'
    assert 'product-catalog.md#1' in ids9 and graph9[0].score > naive9[0].score, '图增强应抬高 K87 产品块的分'

    # [10] 无实体可链时退回纯向量，并显式标注
    noent, diag10 = graph_retrieve(index, '今天天气怎么样', top_n=3)
    print('[10] fallback=' + diag10['fallback'] + ' rows=' + str(len(noent)))
    assert diag10['fallback'] == 'no_entity_linked', '无实体应标注退回'
    assert noent, '退回后仍应给出向量结果'

    # [11] 空 query / 空索引兜底
    empty, diag11 = graph_retrieve(index, '   ')
    assert empty == [] and diag11['fallback'] == 'empty_query_or_index', '空 query 应直接返回空'
    blank = build_graph_index({})
    assert graph_retrieve(blank, '质保')[0] == [], '空索引应返回空'
    assert blank.graph.stats()['entities'] == 0, '空索引不应有实体'
    print('[11] 空 query / 空索引兜底正常')

    # [12] 阈值有实测依据：无关问题低于阈值，真问题高于阈值
    unrelated, _d12 = graph_retrieve(index, '量子计算机价格', top_n=3)
    related, _d13 = graph_retrieve(index, '显示器支架保修几个月', top_n=3)
    print('[12] 阈值 ' + str(MIN_SCORE) + '：无关 top1 ' + str(unrelated[0].score)
          + ' / 真问题 top1 ' + str(related[0].score))
    assert unrelated[0].score < MIN_SCORE < related[0].score, '阈值应落在无关与真问题之间'

    # [13] 问答三态 + 未命中不调 LLM
    def boom(_messages):
        raise RuntimeError('模拟超时')

    calls = {'n': 0}

    def must_not_call(_messages):
        calls['n'] += 1
        raise AssertionError('不该调用 LLM')

    r_empty = graph_answer(index, '量子计算机价格', llm=must_not_call)
    assert r_empty['llm_calls'] == 0 and r_empty['note'] == 'no_hit', '低于阈值不应调 LLM'
    r_err = graph_answer(index, '显示器支架保修几个月', llm=boom)
    assert r_err['note'] == 'llm_error' and 'RuntimeError' in r_err['answer'], 'LLM 异常应兜底'
    r_ok = graph_answer(index, '显示器支架保修几个月', llm=lambda m: '支架类质保 6 个月 [1]')
    assert r_ok['note'] == 'ok' and r_ok['citations'], '正常路径应带引用'
    print('[13] 问答三态：' + r_empty['note'] + ' / ' + r_err['note'] + ' / ' + r_ok['note']
          + '，引用 ' + str([c['chunk_id'] for c in r_ok['citations']]))

    # [14] 类别摘要：成员与政策都要在，且标明政策来源块
    summary = category_summary(index, '支架类')
    print('[14] 摘要：' + summary.replace(NL, ' / '))
    assert '显示器支架' in summary and '耳机支架' in summary, '摘要应列出两个支架成员'
    assert '质保6个月' in summary, '摘要应带政策'
    assert category_summary(index, '不存在的类') == '', '未知类别应返回空串'

    # [15] 上下文预算与引用编号
    # 2026-12-16 修了 rag_retriever.build_context 的截断：之前取 body[:budget] 再拼 '...'，总长
    # 会超预算最多 3 字符（预算 120 实测 123）。现在 '...' 算在预算里，严格不超过 max_chars；
    # 图关系事实块也计入同一个预算。此前本组按「预算 + 4」宽松断言，现在收紧到 max_chars。
    budget = graph_answer(index, '显示器支架保修几个月', llm=lambda m: 'OK [1]', max_chars=120)
    assert len(budget['context']) <= 120, '上下文不应超预算'
    assert budget['citations'][0]['id'] == 1, '引用编号应从 1 开始'
    print('[15] 预算 120 字符 -> context ' + str(len(budget['context'])) + ' 字符（含图关系事实），引用 '
          + str(len(budget['citations'])) + ' 条')

    # ---- 以下在全量语料（含售后手册 PDF）上验证 12/15 修的三处抽取缺陷 ----
    # 上面 [1]~[15] 跑的是 CORE_DOCS 基线，故意不含 PDF：那是分节切块后的 16 块，
    # 断言数字必须能复现。凡「PDF 才有的东西」的断言一律放到全量语料这一段。
    full_docs, full_skipped = load_knowledge_base()
    full = build_graph_index(full_docs)
    print(NL + '[16] 全量语料 ' + str(len(full_docs)) + ' 篇 / ' + str(len(full.chunks)) + ' 块 图 '
          + str(full.graph.stats()) + ' 跳过 ' + str(full_skipped))

    # [16] 政策抽取不串号：一行里有多组数字时，只取紧贴量词的那组。
    # 旧实现 join 了一行里所有数字，抽出过「8715天质量问题换新」（7 天 + 15 天被拼一起）。
    assert _parse_policy_clause('全品类支持 7 天质量问题换新') == [('全品类', '7天质量问题换新')], '换新天数字应单个'
    assert _parse_policy_clause('7 天无理由退货仅限未拆封') == [], '无「换新」不应成政策'
    assert _parse_policy_clause('质保期按品类划分：键盘类、鼠标类 12 个月') == [
        ('键盘类', '质保12个月'), ('鼠标类', '质保12个月')], '冒号后的类别列表应逐个成政策'
    assert _parse_policy_clause('扣 5% 折旧后退款') == [], '无「个月」不应成政策'
    policy_names = {name for name, entity in full.graph.entities.items() if entity.kind == 'policy'}
    print('[16] 政策实体：' + str(sorted(policy_names)))
    assert '8715天质量问题换新' not in policy_names, '数字不应被拼成一个号'
    assert policy_names == {'7天质量问题换新', '15天质量问题换新', '质保12个月', '质保6个月',
                            '质保3个月'}, '政策实体应为这 5 个'

    # [17] PDF 的品类质保表入图：六个类别全都要挂上政策。
    # 旧实现按「，」切句，「扩展坞类、支架类 6 个月」这句被整句丢弃 —— 扩展坞类、包类
    # 只有产品挂靠没有政策，问「扩展坞类质保多久」时图检索（0.287）反而低于纯向量（0.410）。
    triples = [(r.head, r.tail) for r in full.graph.relations if r.label == 'has_policy']
    print('[17] has_policy：' + str(sorted(triples)))
    for pair in (('扩展坞类', '质保6个月'), ('包类', '质保3个月'), ('键盘类', '质保12个月')):
        assert pair in triples, 'PDF 品类质保表应入图：' + str(pair)
    assert not any('仅由产品推断' in note for note in full.notes), '不应再有类别缺政策'
    ask17 = graph_retrieve(full, '扩展坞类质保多久', top_n=3)[0]
    naive17 = naive_retrieve(full, '扩展坞类质保多久', top_n=3)
    print('[17] 「扩展坞类质保多久」图 ' + str([('%.3f' % h.score, h.chunk.chunk_id) for h in ask17])
          + ' / 纯向量 ' + str([('%.3f' % h.score, h.chunk.chunk_id) for h in naive17]))
    assert ask17[0].score > naive17[0].score, '政策入图后图检索应好于纯向量'

    # [18] 故障实体：从「设备 + 现象：方案」抽出来挂到产品上，并能让故障问题命中故障块。
    # 修复前「USB 扩展坞掉盘怎么办」图 top1 是 product-catalog.md#5（产品块，0.446），
    # 正确块 after-sales-handbook.pdf#13 被挤到第 3（0.229）—— 图增强比纯向量还差。
    faults = {name: entity for name, entity in full.graph.entities.items() if entity.kind == 'fault'}
    print('[18] 故障实体 ' + str(len(faults)) + ' 个：' + str(sorted(faults)))
    assert len(faults) == 8, '售后手册有 8 条故障，应全抽到'
    stuck = faults['USB 扩展坞掉盘']
    assert stuck.aliases == ['掉盘'], '故障实体应把现象登记成别名'
    assert 'after-sales-handbook.pdf#13' in stuck.chunk_ids, '故障块应记在故障实体上'
    assert ('USB 扩展坞掉盘', 'USB 扩展坞') in [(r.head, r.tail) for r in full.graph.relations], '应挂到产品'
    assert 'USB 扩展坞掉盘' in link_entities('USB扩展坞掉盘怎么办', full.graph), '不带空格也要链得上'
    for query, expect in (('USB 扩展坞掉盘怎么办', 'after-sales-handbook.pdf#13'),
                          ('无线鼠标 M2 指针漂移怎么处理', 'after-sales-handbook.pdf#11')):
        got = graph_retrieve(full, query, top_n=3)[0]
        print('[18] 「' + query + '」图 top1 ' + ('%.3f' % got[0].score) + ' ' + got[0].chunk.chunk_id)
        assert got[0].chunk.chunk_id == expect, '故障问题 top1 应为故障块：' + query

    # [19] 类别实体不当答案块：它的块不给邻近度加分。
    # 加 PDF 政策段之后，「哪款键盘适合办公打字」图 top1 一度退到 after-sales-handbook.pdf#5
    # （政策块 0.409），把真正该答的 product-catalog.md#1 挤到第 2 —— 因为政策块挂在类别实体上，
    # 拿了 prox=1.0，而产品块要 1 跳只有 0.5。跳过 category 的块之后 top1 回到产品块。
    pick = graph_retrieve(full, '哪款键盘适合办公打字，多少钱', top_n=3)[0]
    print('[19] 「哪款键盘适合办公打字，多少钱」图 top1 ' + ('%.3f' % pick[0].score) + ' '
          + pick[0].chunk.chunk_id)
    assert pick[0].chunk.chunk_id == 'product-catalog.md#1', '选购类问题 top1 应是产品块'

    # ---- 以下验证 12/16 新增的图路径事实（复合问题：故障 + 政策意图）----

    # [20] 复合问题「USB 扩展坞掉盘了，还在质保期内吗？」：故障块 + 政策结论同时进上下文。
    # 12/15 收尾时记的遗留项：该问题 top3 是 pdf#13、pdf#12、product-catalog.md#5，
    # 政策块 after-sales-handbook.pdf#5（0.380）排第 4 —— 政策块余弦只有 0.213，光靠 prox 加
    # 0.15 挤不过 0 跳的故障块。但图里明明已有「扩展坞类 -has_policy-> 质保6个月」这条路径，
    # 之前只把它当重排信号，没写进上下文；现在由 graph_answer 以【图关系事实】给出。
    seen20: dict[str, Any] = {}

    def fake20(messages):
        seen20['messages'] = messages
        return '扩展坞类质保 6 个月 [1]'

    r20 = graph_answer(full, 'USB 扩展坞掉盘了，还在质保期内吗？', llm=fake20)
    facts20 = r20['diag']['facts']
    print('[20] 复合问题 intents=' + str(r20['diag']['intents']) + ' facts=' + str(facts20))
    assert r20['note'] == 'ok' and r20['diag']['intents'] == ['质保'], '应识别出质保意图'
    assert facts20 == ['扩展坞类 -has_policy-> 质保6个月（依据块 after-sales-handbook.pdf#5）'], '事实应来自图上路径'
    assert r20['context'].startswith('【图关系事实】'), '上下文应先给图关系事实'
    assert '质保6个月' in seen20['messages'][1]['content'], 'LLM 应收到政策事实'
    assert 'after-sales-handbook.pdf#13' in [c['chunk_id'] for c in r20['citations']], '故障块仍应在上下文里'
    assert len(r20['context']) <= 600, '加入事实块后总长仍不应超预算'

    # [21] 换新意图走「键盘类 belongs_to 全品类 has_policy 换新」两跳：新补的覆盖面边让换新政策可达。
    r21 = graph_answer(full, '机械键盘 K87 按键连击能换新吗？', llm=lambda m: '可以 [1]')
    facts21 = r21['diag']['facts']
    print('[21] 换新 facts=' + str(facts21))
    assert ('键盘类', '全品类') in [(r.head, r.tail) for r in full.graph.relations], '各类别应挂到全品类'
    assert any('15天质量问题换新' in f and '全品类' in f for f in facts21), '换新事实应经全品类到达'
    assert all('换新' in f for f in facts21), '只给与意图匹配的政策'
    assert 'after-sales-handbook.pdf#10' in [c['chunk_id'] for c in r21['citations']], '故障块仍应在上下文里'

    # [22] 另一个质保复合问题：无线鼠标 M2 指针漂移，质保多久？—— 只给质保政策，不混入换新。
    r22 = graph_answer(full, '无线鼠标 M2 指针漂移，质保多久？', llm=lambda m: '12 个月 [1]')
    print('[22] 鼠标质保 facts=' + str(r22['diag']['facts']))
    assert any('鼠标类' in f and '质保12个月' in f for f in r22['diag']['facts']), '应有鼠标类质保事实'
    assert r22['diag']['facts'] and all('质保' in f for f in r22['diag']['facts']), '不应混入换新政策'

    # [23] 不该贴事实的三种情况：无政策意图 / 选购问题 / 图里没建该类政策（退货、运费）。
    for q23 in ('USB 扩展坞掉盘怎么办', '哪款键盘适合办公打字，多少钱', '包类退货要运费吗'):
        _hits23, diag23 = graph_retrieve(full, q23, top_n=3)
        print('[23] 「' + q23 + '」intents=' + str(diag23['intents']) + ' facts=' + str(len(diag23['facts'])))
        assert diag23['facts'] == [], '不应凭空贴政策事实：' + q23

    print(NL + '=== GraphRAG 对照自测通过：规则建图 + 实体链接 + 2 跳邻域扩展 '
          '+ 三分项重排 + 四类兜底 + 类别摘要 + 故障实体 + 图路径事实 ===')
    return 0


if __name__ == '__main__':
    sys.exit(main())
