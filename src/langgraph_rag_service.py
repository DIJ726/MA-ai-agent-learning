'''langgraph_rag_service.py — 把 RAG 检索接进 LangGraph 客服工作流（第 6 周周五产物）。

本周主线：CrewAI 多智能体 + RAG。周四（rag_retriever.py）已经把
「切分 → Embedding → 召回 → 重排 → 拼接 → 生成」四段链路手搓通了，
但那是一条**直线函数调用**：answer_with_rag(index, query) 一路走到底。
周五要解决的是「耦合」——检索要能像其它处理分支一样，成为图里的一个节点：
可被条件边分流、可中断、可持久化、可替换。

链路：
  normalize → route_empty → [empty_node / classify]
  classify → route_by_intent → [retrieve_node / order_node / chat_node]
  retrieve_node → route_retrieve → [answer_node / no_hit_node]
  answer_node / no_hit_node / order_node / chat_node / empty_node → finalize → END

三个设计选择（为什么这么切）：

1. **检索与生成拆成两个节点**，而不是一个节点干完。
   - 好处一：检索结果（retrieved / context / citations）中途就落进状态快照，
     不调 LLM 也能 `snapshot()` 出来看「到底召回了什么」，排错不用靠猜。
   - 好处二：未命中时条件边直接走 no_hit_node，**不花一次 LLM 调用**去问
     一个无依据的问题——这是周四 answer_with_rag 兜底思路在图上的等价写法。
   - 代价：状态里多存一份 context（几 KB），换来的是可观测性。

2. **检索器做成可注入依赖**（`RagDeps.retriever`），默认才用 rag_retriever.retrieve。
   这样离线自测能确定性地造「空召回」「检索抛异常」两种情况，不必依赖语料碰运气；
   也方便以后换成 chroma / faiss / 远程检索服务，只改这一处。

3. **相关度阈值 min_score 放在图上，而不是向量库里**。
   VectorStore.search 永远返回 top_k（哪怕全不相关），这是检索层的正确行为；
   「够不够格回答」是业务判断，属于图的职责。阈值过滤在 retrieve_node 里做完，
   下游 answer_node 拿到的就一定是「过了线」的资料。

依赖注入（对齐 min_agent.ReActAgent / CustomerServiceAgent 的注入约定）：
  - retriever(query) -> (候选, 重排后)：默认 rag_retriever.retrieve 绑好索引。
  - answer_llm(messages) -> str：默认 rag_retriever._default_llm（chat_completion, 温度 0.2）。
  - classify_llm(messages) -> dict|None：默认 chat_with_llm.chat_json。
  - chat_llm(messages) -> str：默认 chat_with_llm.chat_completion。
  - tool_executor(name, arguments) -> str：默认 tools.execute_tool（订单分支复用 W4 的 MCP 查单工具）。
离线自测全部注入假实现：不读密钥、不发真实 HTTP。

边界（如实）：
  - 索引在进程内建（33 块级别，毫秒级；2026-12-19 分节切块后 16 md 块 + 17 PDF 块）；每轮不重建，但也没有增量更新——
    知识库改动要重启进程或手动 rebuild。
  - 相关度阈值是对「哈希词面向量 + 字面覆盖度」调的，换真实 embedding 后要重调；
    默认 0.15 是按本机离线向量实测取的（2026-12-19 分节切块后复测）：相关问题
    top1 0.27~0.65，无关问题（天气、写诗、寒暄、量子计算机）0.10~0.18，另有
    0.156~0.184 的少量噪声会漏过阈值（0.15 仍在缝里但偏松）；换真实 embedding 必须重测。
  - 未命中一律回「转人工」，没有做「澄清式追问」（反问型号）这一档。
  - 订单分支只读查询，没有接 RAG（订单是结构化数据，不适合走向量检索）。
'''

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

import rag_retriever
from rag_retriever import (CORE_DOCS, RagIndex, build_context, build_index,
                          load_knowledge_base, retrieve)
from tools import execute_tool

NL = chr(10)

# ---------------------------------------------------------------------------
# 一、意图常量与关键词兜底规则（LLM 不可用时回退）
# ---------------------------------------------------------------------------
INTENT_KB = 'kb_query'
INTENT_ORDER = 'order_query'
INTENT_CHITCHAT = 'chitchat'

# 知识库类问题：问规格、价格、售后、兼容性——这些答案只在资料里，模型不该凭记忆答
_KB_KEYWORDS = ('规格', '参数', '保修', '质保', '售后', '配送', '发货', '退货', '换新', '发票',
                '多少钱', '价格', '售价', '支持', '兼容', '说明书', '怎么用', '能连', '可以用',
                'k87', 'm2', '扩展坞', '支架', '内胆包', '轴体', '接收器', '孔距', '承重')
_ORDER_KEYWORDS = ('订单', '单号', '物流', '快递', 'so-', '查单')

INTENT_TO_NODE = {
    INTENT_KB: 'retrieve_node',
    INTENT_ORDER: 'order_node',
    INTENT_CHITCHAT: 'chat_node',
}

_INTENT_SYSTEM_PROMPT = NL.join([
    '你是电商客服的意图分类器。只把用户消息归到以下三类之一：',
    '- ' + INTENT_KB + '：询问商品规格、价格、兼容性、售后质保、配送退货等需要查资料的问题。',
    '- ' + INTENT_ORDER + '：查询自己的订单、单号、物流、快递。',
    '- ' + INTENT_CHITCHAT + '：寒暄、闲聊、与商品和订单无关的内容。',
    '只输出 JSON：{“intent”: “三选一”, “reason”: “一句话理由”}。',
])

_CHAT_SYSTEM_PROMPT = (
    '你是友好的电商客服，回答简洁；商品与售后问题要查知识库，不凭记忆编造价格或参数。'
)

RAG_SYSTEM_PROMPT = rag_retriever.RAG_SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# 二、State：RAG 客服工作流的共享状态
# ---------------------------------------------------------------------------
class RagServiceState(TypedDict):
    '''RAG 客服工作流状态。

    字段说明：
        user_input: 本轮用户原始输入（每轮 invoke 唯一显式传入的字段）。
        normalized: 规范化输入（去首尾空白）。
        intent: kb_query / order_query / chitchat。
        classify_source: 意图来源，``llm`` 或 ``keyword``。
        retrieved: 过阈值后的检索结果摘要（chunk_id / doc_id / score / 正文前 80 字）。
        candidate_count: 重排后、过阈值**前**的候选条数，用于解释为什么没命中。
        context: 拼接好的检索资料文本（带 [编号] 标注）。
        citations: 引用清单（编号 / chunk_id / doc_id / score）。
        retrieve_error: 检索异常信息；正常为空串。
        reply: 本轮回复。
        last_node: 本轮走到的处理节点名。
        route_note: 备注，``no_hit`` / ``retrieve_error`` / ``llm_error`` /
            ``empty_answer`` / ``empty_input``；正常为空串。
        llm_calls: 本轮实际发生的 LLM 调用次数（用于断言「未命中不花调用」）。
        history: 跨轮累积的问答历史。
        turns: 已完成轮次。
        steps: 本轮节点链路（normalize 时重置，不跨轮累积）。
    '''

    user_input: str
    normalized: str
    intent: str
    classify_source: str
    retrieved: list[dict[str, Any]]
    candidate_count: int
    context: str
    citations: list[dict[str, Any]]
    retrieve_error: str
    reply: str
    last_node: str
    route_note: str
    llm_calls: int
    history: list[dict[str, str]]
    turns: int
    steps: list[str]


# ---------------------------------------------------------------------------
# 三、依赖
# ---------------------------------------------------------------------------
def _default_classify(messages: list[dict]) -> Optional[dict]:
    '''默认意图分类：chat_json 拿结构化 JSON；解析失败返回 None 交给关键词兜底。'''
    import chat_with_llm

    data, _raw = chat_with_llm.chat_json(messages)
    return data if isinstance(data, dict) else None


def _default_answer(messages: list[dict]) -> str:
    '''默认生成：走 rag_retriever 的默认 LLM（chat_completion，温度 0.2）。'''
    return rag_retriever._default_llm(messages)


def _default_chat(messages: list[dict]) -> str:
    import chat_with_llm

    return chat_with_llm.chat_completion(messages)


def _ensure_order_tools() -> None:
    '''把 W4 的 MCP 订单工具桥接进注册表（幂等）；失败不抛，订单分支自己会兜底。'''
    try:
        from langgraph_customer_service import _ensure_tools

        _ensure_tools()
    except Exception:  # noqa: BLE001 - 订单工具不可用不应拖垮知识库问答
        return


def _build_default_index() -> RagIndex:
    '''载入 data/knowledge 建索引（离线 HashingEmbedder，不读密钥、不发网络）。'''
    docs, _skipped = load_knowledge_base()
    return build_index(docs)


@dataclass
class RagDeps:
    '''节点运行所需依赖，全部可注入，便于离线自测。

    属性:
        retriever: ``(query) -> (候选, 重排后)``；默认绑好索引的 rag_retriever.retrieve。
        answer_llm: 生成调用器 ``(messages) -> str``。
        classify_llm: 分类调用器 ``(messages) -> dict|None``。
        chat_llm: 闲聊调用器 ``(messages) -> str``。
        tool_executor: 工具分派器 ``(name, arguments) -> str``（订单分支用）。
        top_k / top_n: 召回条数 / 重排保留条数。
        max_chars: 拼接资料字符预算。
        min_score: 相关度阈值，低于它的命中视为未命中。
    '''

    retriever: Callable[[str], tuple[list[Any], list[Any]]]
    answer_llm: Callable[[list[dict]], str] = _default_answer
    classify_llm: Callable[[list[dict]], Optional[dict]] = _default_classify
    chat_llm: Callable[[list[dict]], str] = _default_chat
    tool_executor: Callable[[str, dict[str, Any]], str] = execute_tool
    top_k: int = 6
    top_n: int = 3
    max_chars: int = 600
    min_score: float = 0.15
    embedder_name: str = 'offline'


def default_deps(index: Optional[RagIndex] = None, **overrides: Any) -> RagDeps:
    '''装配默认真实依赖：索引 + 真实 LLM + 订单工具；overrides 覆盖任意字段。'''
    _ensure_order_tools()
    idx = index or _build_default_index()

    def retriever(query: str) -> tuple[list[Any], list[Any]]:
        return retrieve(idx, query, top_k=overrides.get('top_k', 6),
                        top_n=overrides.get('top_n', 3))

    kwargs: dict[str, Any] = {
        'retriever': retriever,
        'embedder_name': getattr(idx.embedder, 'name', 'unknown'),
    }
    kwargs.update(overrides)
    return RagDeps(**kwargs)


# ---------------------------------------------------------------------------
# 四、节点
# ---------------------------------------------------------------------------
def _summarize(hit: Any) -> dict[str, Any]:
    '''把 Hit 压成可 JSON 化的摘要，落进状态快照（正文截前 80 字够排查用）。'''
    return {
        'chunk_id': hit.chunk.chunk_id,
        'doc_id': hit.chunk.doc_id,
        'score': hit.score,
        'text': hit.chunk.text[:80],
    }


def _find_order_id(text: str) -> Optional[str]:
    '''从文本里抠订单号（SO- + 数字），大小写不敏感；不用正则，便于跨平台。'''
    upper = (text or '').upper()
    start = upper.find('SO-')
    while start != -1:
        pos = start + 3
        digits = ''
        while pos < len(upper) and upper[pos].isdigit():
            digits += upper[pos]
            pos += 1
        if digits:
            return upper[start:pos]
        start = upper.find('SO-', start + 1)
    return None


def _classify_keyword(text: str) -> str:
    '''离线关键词规则：先判订单（有单号特征最明确），再判知识库，最后归闲聊。'''
    lowered = (text or '').lower()
    if _find_order_id(lowered) or any(kw in lowered for kw in _ORDER_KEYWORDS):
        return INTENT_ORDER
    if any(kw in lowered for kw in _KB_KEYWORDS):
        return INTENT_KB
    return INTENT_CHITCHAT


def _build_nodes(deps: RagDeps) -> dict[str, Callable[[RagServiceState], dict[str, Any]]]:
    '''按依赖组装节点；节点只通过闭包拿 deps，不直接读全局 LLM。'''

    def normalize_node(state: RagServiceState) -> dict[str, Any]:
        '''规范化输入，并把本轮链路 / LLM 计数清零（两者都不跨轮累积）。'''
        raw = state.get('user_input', '') or ''
        return {'normalized': raw.strip(), 'steps': ['normalize'], 'llm_calls': 0}

    def classify_node(state: RagServiceState) -> dict[str, Any]:
        '''意图分类：先 LLM JSON，失败或非法枚举降级关键词。'''
        messages = [
            {'role': 'system', 'content': _INTENT_SYSTEM_PROMPT},
            {'role': 'user', 'content': state.get('user_input', '')},
        ]
        intent: Optional[str] = None
        source = 'keyword'
        try:
            data = deps.classify_llm(messages)
            if isinstance(data, dict):
                candidate = str(data.get('intent', '')).strip()
                if candidate in INTENT_TO_NODE:
                    intent = candidate
                    source = 'llm'
        except Exception:  # noqa: BLE001 - 分类失败不阻断，降级关键词
            intent = None
        if intent is None:
            intent = _classify_keyword(state.get('normalized', ''))
        return {'intent': intent, 'classify_source': source,
                'steps': state.get('steps', []) + ['classify']}

    def retrieve_node(state: RagServiceState) -> dict[str, Any]:
        '''检索节点：召回 + 重排 + 阈值过滤 + 拼接，结果直接落进状态。

        检索抛异常时不让整轮崩：记 retrieve_error，交给 no_hit_node 出可读话术。
        '''
        query = state.get('user_input', '').strip()
        steps = state.get('steps', []) + ['retrieve']
        try:
            _raw, hits = deps.retriever(query)
        except Exception as exc:  # noqa: BLE001 - 检索不可用要给话术，不给堆栈
            return {
                'retrieved': [], 'candidate_count': 0, 'context': '', 'citations': [],
                'retrieve_error': type(exc).__name__ + ': ' + str(exc),
                'last_node': 'retrieve_node', 'steps': steps,
            }
        kept = [h for h in hits if h.score >= deps.min_score]
        context, citations = build_context(kept, max_chars=deps.max_chars)
        return {
            'retrieved': [_summarize(h) for h in kept],
            'candidate_count': len(hits),
            'context': context,
            'citations': citations,
            'retrieve_error': '',
            'last_node': 'retrieve_node',
            'steps': steps,
        }

    def answer_node(state: RagServiceState) -> dict[str, Any]:
        '''生成节点：拿 context 拼 prompt 调 LLM；异常 / 空串都出可读兜底，不裸奔。'''
        query = state.get('user_input', '').strip()
        context = state.get('context', '')
        messages = [
            {'role': 'system', 'content': RAG_SYSTEM_PROMPT},
            {'role': 'user', 'content': '【检索资料】' + NL + context + NL + NL + '【问题】' + query},
        ]
        note = ''
        try:
            answer = (deps.answer_llm(messages) or '').strip()
        except Exception as exc:  # noqa: BLE001 - 模型不可用时退回原始资料
            answer = ('【LLM 暂时不可用】' + type(exc).__name__
                      + '；以下为检索到的原始资料：' + NL + context)
            note = 'llm_error'
        if not answer and not note:
            answer = '【空回复】模型未返回内容；以下为检索到的原始资料：' + NL + context
            note = 'empty_answer'
        calls = state.get('llm_calls', 0) + 1
        return {
            'reply': answer,
            'last_node': 'answer_node',
            'route_note': note,
            'llm_calls': calls,
            'steps': state.get('steps', []) + ['answer'],
        }

    def no_hit_node(state: RagServiceState) -> dict[str, Any]:
        '''未命中分支：不调 LLM，直接说明并引导补充信息 / 转人工。

        区分两种未命中：检索异常（检索层挂了）和真的没检索到（阈值挡下）。
        '''
        error = state.get('retrieve_error', '')
        if error:
            reply = '知识库检索暂时不可用：' + error + '；请稍后重试，或转人工客服。'
            note = 'retrieve_error'
        else:
            reply = ('知识库里没有检索到与这个问题相关的资料（候选 ' + str(state.get('candidate_count', 0))
                     + ' 条，均低于相关度阈值）；可以说得具体些（比如型号），或转人工客服。')
            note = 'no_hit'
        return {
            'reply': reply,
            'last_node': 'no_hit_node',
            'route_note': note,
            'steps': state.get('steps', []) + ['no_hit'],
        }

    def order_node(state: RagServiceState) -> dict[str, Any]:
        '''订单分支：有单号查一单，没有就提示补单号；工具异常回可读话术。'''
        order_id = _find_order_id(state.get('user_input', ''))
        if not order_id:
            return {
                'reply': '请提供订单号（形如 SO-20261101），我帮你查这单的进度。',
                'last_node': 'order_node',
                'route_note': '',
                'steps': state.get('steps', []) + ['order'],
            }
        try:
            observation = deps.tool_executor('get_order', {'order_id': order_id})
            note = ''
        except Exception as exc:  # noqa: BLE001 - 工具挂了给话术，不误报查到订单
            observation = '查单暂时不可用：' + type(exc).__name__ + ': ' + str(exc) + '；请稍后重试。'
            note = 'tool_error'
        return {
            'reply': observation,
            'last_node': 'order_node',
            'route_note': note,
            'steps': state.get('steps', []) + ['order'],
        }

    def chat_node(state: RagServiceState) -> dict[str, Any]:
        '''闲聊分支：普通 LLM 应答；异常兜固定话术。'''
        messages = [
            {'role': 'system', 'content': _CHAT_SYSTEM_PROMPT},
            {'role': 'user', 'content': state.get('user_input', '')},
        ]
        try:
            reply = deps.chat_llm(messages)
            note = ''
        except Exception:  # noqa: BLE001 - 模型不可用给兜底
            reply = '我可以帮你查商品资料或订单，换个说法再试试。'
            note = 'llm_error'
        return {
            'reply': reply,
            'last_node': 'chat_node',
            'route_note': note,
            'llm_calls': state.get('llm_calls', 0) + 1,
            'steps': state.get('steps', []) + ['chat'],
        }

    def empty_node(state: RagServiceState) -> dict[str, Any]:
        '''空输入：不进分类、不检索、不调模型。'''
        return {
            'reply': '你还没有说具体问题；可以问某款商品的规格 / 价格 / 售后，或给我订单号。',
            'last_node': 'empty_node',
            'route_note': 'empty_input',
            'steps': state.get('steps', []) + ['empty'],
        }

    def finalize_node(state: RagServiceState) -> dict[str, Any]:
        '''收尾：历史与轮次从快照恢复后累积，链路收口。'''
        history = state.get('history', []) + [
            {'role': 'user', 'content': state.get('user_input', '')},
            {'role': 'assistant', 'content': state.get('reply', '')},
        ]
        return {
            'history': history,
            'turns': state.get('turns', 0) + 1,
            'steps': state.get('steps', []) + ['finalize'],
        }

    return {
        'normalize': normalize_node,
        'classify': classify_node,
        'retrieve_node': retrieve_node,
        'answer_node': answer_node,
        'no_hit_node': no_hit_node,
        'order_node': order_node,
        'chat_node': chat_node,
        'empty_node': empty_node,
        'finalize': finalize_node,
    }


# ---------------------------------------------------------------------------
# 五、条件路由
# ---------------------------------------------------------------------------
def route_empty(state: RagServiceState) -> str:
    '''空输入直接提示，否则进分类。'''
    return 'empty_node' if not state.get('normalized', '').strip() else 'classify'


def route_by_intent(state: RagServiceState) -> str:
    '''按意图分流；未知意图兜底闲聊。知识库意图进检索节点。'''
    return INTENT_TO_NODE.get(state.get('intent', ''), 'chat_node')


def route_retrieve(state: RagServiceState) -> str:
    '''检索后的分流：有合格命中才花 LLM 调用，否则走未命中话术。'''
    return 'answer_node' if state.get('retrieved') else 'no_hit_node'


# ---------------------------------------------------------------------------
# 六、图组装与门面
# ---------------------------------------------------------------------------
def build_graph(checkpointer: Any | None = None, deps: Optional[RagDeps] = None):
    '''组装并编译 RAG 客服图；checkpointer 开启按 thread_id 的多轮持久化。'''
    if deps is None:
        deps = default_deps()
    nodes = _build_nodes(deps)
    builder = StateGraph(RagServiceState)

    for name, func in nodes.items():
        builder.add_node(name, func)

    builder.add_edge(START, 'normalize')
    builder.add_conditional_edges('normalize', route_empty)
    builder.add_conditional_edges('classify', route_by_intent)

    # 检索节点是这一版的核心：分叉出「答」与「不答」两条路
    builder.add_conditional_edges('retrieve_node', route_retrieve)
    builder.add_edge('answer_node', 'finalize')
    builder.add_edge('no_hit_node', 'finalize')

    builder.add_edge('order_node', 'finalize')
    builder.add_edge('chat_node', 'finalize')
    builder.add_edge('empty_node', 'finalize')
    builder.add_edge('finalize', END)

    return builder.compile(checkpointer=checkpointer)


class RagServiceAgent:
    '''RAG 客服门面：持有一个 checkpointer，按 thread_id 维持多轮会话。

    用法::

        agent = RagServiceAgent()          # 真实路径：读 .env、建索引、调真实模型
        agent.chat('K87 键盘售后质保多久？', thread_id='u1')
        agent.snapshot('u1')['retrieved']  # 看这轮到底召回了哪些块
    '''

    def __init__(self, deps: Optional[RagDeps] = None, index: Optional[RagIndex] = None,
                 checkpointer: Any | None = None) -> None:
        self._deps = deps or default_deps(index)
        self._checkpointer = checkpointer or MemorySaver()
        self._graph = build_graph(checkpointer=self._checkpointer, deps=self._deps)

    def chat(self, user_input: str, thread_id: str = 'default') -> dict[str, Any]:
        '''跑一轮；只传本轮输入，其余字段由节点从快照恢复。'''
        config = {'configurable': {'thread_id': thread_id}}
        return self._graph.invoke({'user_input': user_input}, config=config)

    def snapshot(self, thread_id: str = 'default') -> dict[str, Any]:
        '''读回某线程当前快照；无快照返回空字典。'''
        config = {'configurable': {'thread_id': thread_id}}
        state = self._graph.get_state(config)
        return dict(state.values) if state and state.values else {}

    def reset(self, thread_id: str = 'default') -> None:
        '''删掉某线程的检查点（新会话 / 换话题时用）。'''
        try:
            self._checkpointer.delete_thread(thread_id)
        except AttributeError:
            return


# ---------------------------------------------------------------------------
# 七、真实路径入口
# ---------------------------------------------------------------------------
def ask_cli(question: str) -> int:
    '''真实路径：载入知识库建索引 → 走完整图 → 打印链路、召回块与回答。'''
    docs, skipped = load_knowledge_base()
    for item in skipped:
        print('跳过：' + item)
    index = build_index(docs)
    print('知识库：' + str(len(docs)) + ' 篇 / ' + str(len(index.store)) + ' 块 / '
          + str(getattr(index.embedder, 'name', 'unknown')))
    agent = RagServiceAgent(index=index)
    state = agent.chat(question, thread_id='cli')
    print('链路：' + ' → '.join(state.get('steps', [])))
    for item in state.get('retrieved', []):
        print('命中 ' + item['chunk_id'] + ' score=' + str(item['score']))
    print('--- 回答 ---')
    print(state.get('reply', ''))
    if state.get('route_note'):
        print('（备注：' + state['route_note'] + '）')
    return 0


# ---------------------------------------------------------------------------
# 八、离线自测：假 LLM + 离线向量，覆盖命中 / 未命中 / 异常 / 持久化 / 分流
# ---------------------------------------------------------------------------
def _self_check() -> None:
    docs, skipped = load_knowledge_base()
    assert not skipped, skipped
    index = build_index(docs)

    calls = {'answer': 0}
    seen = {'context': ''}

    def fake_answer(messages: list[dict]) -> str:
        calls['answer'] += 1
        seen['context'] = messages[-1]['content']
        return '（假 LLM）K87 键盘售价 ¥329.00，办公打字适用 [1]。'

    def fake_classify(messages: list[dict]) -> dict:
        text = messages[-1]['content']
        if _find_order_id(text) or any(k in text for k in _ORDER_KEYWORDS):
            return {'intent': INTENT_ORDER, 'reason': '订单'}
        if any(k in text for k in ('规格', '价格', '保修', '质保', '售后', '多少钱', 'K87')):
            return {'intent': INTENT_KB, 'reason': '查资料'}
        return {'intent': INTENT_CHITCHAT, 'reason': '闲聊'}

    def fake_chat(_messages: list[dict]) -> str:
        return '（假 LLM）你好，我是客服。'

    def fake_tool(name: str, arguments: dict[str, Any]) -> str:
        return '订单 ' + str(arguments.get('order_id')) + '：张伟 / 机械键盘 K87 / ¥329.00 / 已完成'

    deps = default_deps(index=index, answer_llm=fake_answer, classify_llm=fake_classify,
                        chat_llm=fake_chat, tool_executor=fake_tool)
    agent = RagServiceAgent(deps=deps, index=index)

    # 1 建索引：基线两篇语料必须在，块数非零；embedder 正常
    # （不断言「目录里只有这两篇」：data/knowledge/ 允许追加语料，多一篇就让断言掀翻的是自测设计问题）
    assert len(index.store) > 0
    missing = set(CORE_DOCS) - set(index.docs)
    assert not missing, '基线语料缺失：' + str(sorted(missing))
    print('[1] 建索引 ' + str(len(index.docs)) + ' 篇 / ' + str(len(index.store)) + ' 块 / '
          + deps.embedder_name)

    # 2 知识库问答：检索节点落状态 → 生成节点拿到资料
    first = agent.chat('K87 键盘多少钱？', thread_id='t1')
    assert first['intent'] == INTENT_KB, first['intent']
    assert first['classify_source'] == 'llm', first['classify_source']
    assert first['retrieved'], first['retrieved']
    assert first['citations'], first['citations']
    assert '329.00' in first['context'], first['context']
    assert '[1]' in first['context'], first['context']
    assert calls['answer'] == 1, calls
    assert '329.00' in seen['context'], seen['context']
    print('[2] 知识库问答：命中 ' + str(len(first['retrieved'])) + ' 块，引用 '
          + str(len(first['citations'])) + ' 条')

    # 3 检索确实是一个独立节点：链路顺序可读，不是「一个节点干完」
    assert first['steps'] == ['normalize', 'classify', 'retrieve', 'answer', 'finalize'], first['steps']
    print('[3] 链路 ' + ' → '.join(first['steps']))

    # 4 阈值过滤生效：保留项都过线，候选数 >= 保留数，保留数受 top_n 限制
    assert all(item['score'] >= deps.min_score for item in first['retrieved']), first['retrieved']
    assert first['candidate_count'] >= len(first['retrieved']), first
    assert len(first['retrieved']) <= deps.top_n, first['retrieved']
    print('[4] 阈值 ' + str(deps.min_score) + ' 过滤后保留 ' + str(len(first['retrieved']))
          + ' / 候选 ' + str(first['candidate_count']) + ' 条（top_n=' + str(deps.top_n) + '）')

    # 5 订单意图不进检索：不走向量、不调生成
    order = agent.chat('帮我查一下订单 SO-20261101', thread_id='t2')
    assert order['intent'] == INTENT_ORDER, order['intent']
    assert order['last_node'] == 'order_node', order['last_node']
    assert '张伟' in order['reply'], order['reply']
    assert not order.get('retrieved'), order.get('retrieved')
    assert 'retrieve' not in order['steps'], order['steps']
    print('[5] 订单分流：' + order['reply'])
    print('    链路 ' + ' → '.join(order['steps']))

    # 6 无单号：提示补单号，不打工具
    noid = agent.chat('我要查订单', thread_id='t2')
    assert noid['last_node'] == 'order_node'
    assert 'SO-' in noid['reply'], noid['reply']
    print('[6] 无单号引导：' + noid['reply'])

    # 7 未命中：注入空检索器 → no_hit_node，LLM 调用数不增
    before = calls['answer']

    def empty_retriever(_query: str) -> tuple[list[Any], list[Any]]:
        return [], []

    dry = RagServiceAgent(deps=default_deps(index=index, answer_llm=fake_answer,
                                            classify_llm=fake_classify, chat_llm=fake_chat,
                                            tool_executor=fake_tool, retriever=empty_retriever),
                          index=index)
    miss = dry.chat('K87 键盘多少钱？', thread_id='m1')
    assert miss['last_node'] == 'no_hit_node', miss['last_node']
    assert miss['route_note'] == 'no_hit', miss['route_note']
    assert calls['answer'] == before, calls
    assert miss['llm_calls'] == 0, miss['llm_calls']
    assert '没有检索到' in miss['reply'], miss['reply']
    print('[7] 未命中兜底（LLM 调用 0 次）：' + miss['reply'])

    # 8 检索抛异常：图不崩，出「暂不可用」话术，备注 retrieve_error
    def broken_retriever(_query: str) -> tuple[list[Any], list[Any]]:
        raise RuntimeError('向量库连接断开')

    broken = RagServiceAgent(deps=default_deps(index=index, answer_llm=fake_answer,
                                              classify_llm=fake_classify, chat_llm=fake_chat,
                                              tool_executor=fake_tool, retriever=broken_retriever),
                             index=index)
    down = broken.chat('K87 键盘多少钱？', thread_id='b1')
    assert down['last_node'] == 'no_hit_node', down['last_node']
    assert down['route_note'] == 'retrieve_error', down['route_note']
    assert '暂时不可用' in down['reply'], down['reply']
    print('[8] 检索异常兜底：' + down['reply'])

    # 9 生成节点异常：回「LLM 暂时不可用」+ 原始资料，不误当成功回答
    def broken_llm(_messages: list[dict]) -> str:
        raise RuntimeError('模型限流')

    bad_llm = RagServiceAgent(deps=default_deps(index=index, answer_llm=broken_llm,
                                               classify_llm=fake_classify, chat_llm=fake_chat,
                                               tool_executor=fake_tool), index=index)
    err = bad_llm.chat('K87 键盘多少钱？', thread_id='e1')
    assert err['last_node'] == 'answer_node', err['last_node']
    assert err['route_note'] == 'llm_error', err['route_note']
    assert '【LLM 暂时不可用】' in err['reply'], err['reply']
    assert '329.00' in err['reply'], '兜底应带上原始检索资料'
    print('[9] 生成异常兜底：' + err['reply'].split(NL)[0] + ' …')

    # 10 生成空串：标 empty_answer，仍返回原始资料
    empty_llm = RagServiceAgent(deps=default_deps(index=index, answer_llm=lambda _m: '   ',
                                                 classify_llm=fake_classify, chat_llm=fake_chat,
                                                 tool_executor=fake_tool), index=index)
    blank = empty_llm.chat('K87 键盘多少钱？', thread_id='e2')
    assert blank['route_note'] == 'empty_answer', blank['route_note']
    assert '【空回复】' in blank['reply'], blank['reply']
    print('[10] 空回复兜底：' + blank['reply'].split(NL)[0] + ' …')

    # 11 无关提问：① 正常分流不走向量检索；② 强制当知识库问题时被阈值挡下、不花 LLM
    casual = agent.chat('今天上海天气怎么样', thread_id='t3')
    assert casual['last_node'] == 'chat_node', casual['last_node']
    assert casual['llm_calls'] == 1, casual['llm_calls']

    forced = RagServiceAgent(deps=default_deps(
        index=index, answer_llm=fake_answer, chat_llm=fake_chat, tool_executor=fake_tool,
        classify_llm=lambda _m: {'intent': INTENT_KB, 'reason': '强制走知识库'},
    ), index=index)
    blocked = forced.chat('今天上海天气怎么样', thread_id='t4')
    assert blocked['last_node'] == 'no_hit_node', blocked['last_node']
    assert blocked['route_note'] == 'no_hit', blocked['route_note']
    assert blocked['candidate_count'] > 0, blocked['candidate_count']
    assert not blocked['retrieved'], blocked['retrieved']
    assert blocked['llm_calls'] == 0, blocked['llm_calls']
    print('[11] 无关提问：正常分流→' + casual['last_node'] + '；强制走知识库→阈值挡下 '
          + str(blocked['candidate_count']) + ' 条候选全部低于 ' + str(deps.min_score)
          + '，LLM 调用 0 次')

    # 12 多轮持久化：t1 两轮后 turns=2、history=4 条，steps 不跨轮累积
    agent.chat('那 K87 的售后质保多久？', thread_id='t1')
    snap = agent.snapshot('t1')
    assert snap['turns'] == 2, snap.get('turns')
    assert len(snap['history']) == 4, snap.get('history')
    assert snap['steps'].count('normalize') == 1, snap['steps']
    print('[12] 持久化 t1：turns=' + str(snap['turns']) + ' history=' + str(len(snap['history']))
          + ' 条，本轮链路 ' + ' → '.join(snap['steps']))

    # 13 空输入：不进分类、不检索、不花 LLM
    blank_in = agent.chat('   ', thread_id='z1')
    assert blank_in['last_node'] == 'empty_node', blank_in['last_node']
    assert blank_in['route_note'] == 'empty_input', blank_in['route_note']
    assert blank_in['llm_calls'] == 0, blank_in['llm_calls']
    print('[13] 空输入：' + blank_in['reply'])

    # 14 拼接预算：max_chars 收紧后 context 变短，引用仍有效
    tight = RagServiceAgent(deps=default_deps(index=index, answer_llm=fake_answer,
                                             classify_llm=fake_classify, chat_llm=fake_chat,
                                             tool_executor=fake_tool, max_chars=120), index=index)
    small = tight.chat('K87 键盘多少钱？', thread_id='c1')
    assert len(small['context']) <= len(first['context']), (len(small['context']), len(first['context']))
    assert small['citations'], small['citations']
    print('[14] 拼接预算 120 字符：context ' + str(len(small['context'])) + ' 字符（默认 '
          + str(len(first['context'])) + '），引用 ' + str(len(small['citations'])) + ' 条')

    print(NL + '=== RAG+LangGraph 融合自测通过：检索作为独立节点 + 阈值过滤 + 未命中/检索异常/'
          '生成异常兜底 + 订单分流 + 多轮持久化 ===')


if __name__ == '__main__':
    import sys

    if len(sys.argv) > 2 and sys.argv[1] == '--ask':
        raise SystemExit(ask_cli(sys.argv[2]))
    try:
        _self_check()
    except AssertionError as exc:
        print('[自测失败] ' + str(exc))
        raise
    except Exception as exc:  # noqa: BLE001 - 兜底给出可读提示，不裸奔堆栈
        print('[运行异常] ' + type(exc).__name__ + ': ' + str(exc))
        raise
