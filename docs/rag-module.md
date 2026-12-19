# RAG 模块地图（W6 整理产物）

> 2026-12-13（周日）整理。本文只做归拢与口径固化，**不改动任何既有代码**。
> 目的：把 W6 分散在根目录的三块 RAG 产物（切分检索 / 图编排 / GraphRAG 对照）收成一张地图，
> 明确每个文件的职责边界、对外签名、调参口径和已知技术债，便于以后换库、换语料、换模型时知道该动哪里。

## 一、文件职责

| 文件 | 行数 | 职责 | 不负责 |
|---|---|---|---|
| `rag_retriever.py` | 1044 | 语料加载、切块、向量化、向量库、召回与重排、上下文拼接、单函数式问答 | 不管流程编排，不做图增强 |
| `langgraph_rag_service.py` | 752 | 把检索**作为一个独立节点**放进 LangGraph：意图路由 → 检索 → 生成 / 未命中话术 | 不管图结构，复用 `rag_retriever` 的检索与拼接 |
| `graphrag_min_demo.py` | 968 | 规则建图（产品→类别→政策）+ 实体链接 + 2 跳扩展 + 三分项重排，只做**对照实验** | 不替代生产检索链路，不接意图路由 |
| `data/knowledge/product-catalog.md` | 57 | 产品语料：6 款外设 + 售后与配送段 | — |
| `data/knowledge/agent-guide.md` | 38 | Agent 入门语料：6 个小节（干扰项来源） | — |
| `data/knowledge/after-sales-handbook.pdf` | 2 页 | 售后手册 PDF（2026-12-14 起，生成物不入库，`scripts/make_pdf_corpus.py` 重建） | — |

三块的关系：`rag_retriever` 是底座，`langgraph_rag_service` 在它上面搭流程，
`graphrag_min_demo` 绕开它的排序逻辑、自己实现一套图增强排序来做**对照**（同语料、同切块参数，只比排序）。

## 二、数据流

```
data/knowledge/*.md
   │ load_knowledge_base()          按扩展名收 .md/.txt/.pdf，坏文件记入 skipped
   ▼
documents: dict[doc_id, text]
   │ chunk_text(chunk_size=180, overlap=60)
   │   · 先按 Markdown 标题硬切小节（2026-12-19 起），块不跨小节；无标题文档（PDF）整篇一节
   │   · 小节内只在块长 60% 之后才找句末 。！？；换行
   │   · 下一块起点回退到行首；续块块首补所属小节标题 ## xxx
   ▼
chunks: list[Chunk(chunk_id='doc#idx', text, meta={'chars','heading'})]
   │ embedder.embed([...], 'document')   离线 HashingEmbedder(256) / 真实 DashScope(1024, max_batch=10)
   ▼
VectorStore.add()  →  search(query_vector, top_k=6)     暴力余弦
   │ rerank(query, raw, top_n=3, alpha=0.6)              0.6·余弦 + 0.4·查询词覆盖度
   ▼
hits: list[Hit(chunk, score)]
   │ build_context(hits, max_chars=600)                   逐块拼 [1] doc#idx + 正文，超预算即停
   ▼
context + citations  →  answer_with_rag() 或 answer_node()
```

## 三、对外签名（想复用就照这张表）

| 层 | 签名 | 返回 |
|---|---|---|
| 切块 | `chunk_text(text, chunk_size=180, overlap=60, doc_id='doc')` | `list[Chunk]`；先按 Markdown 标题硬切小节再在小节内切，块不跨节 |
| 向量 | `HashingEmbedder.embed(texts, text_type)` / `DashScopeEmbedder.embed(...)` | `list[list[float]]`；DashScope 瞬时错误按 `retry: RetryPolicy` 退避重试，`transport` 可注入假 HTTP |
| 重试 | `RetryPolicy(attempts=3, base_delay=0.5, max_delay=4.0, sleep=time.sleep)` / `_retry_call(fn, policy)` / `TransientError(RuntimeError)` | 只重试 `TransientError`；`sleep` 可注入用于离线断言 |
| 选型 | `resolve_embedder(mode='auto')`，`mode in {'auto','offline','dashscope'}` | `(实例, 说明)` |
| 建库 | `build_index(documents, embedder=None, chunk_size=180, overlap=60, index_path=None, incremental=False)` | `RagIndex(embedder, store, docs, notes)`；`notes` 记增量复用 / 重建 / 移除与退回原因 |
| 落盘 | `VectorStore.save(path, meta=None)` / `VectorStore.load_with_meta(path)` | `Path` / `(VectorStore, meta)`；`load(path)` 旧读法不变；meta 记 `embedder` / `chunk_size` / `overlap` / `chunker` / `fingerprints`，`chunker` 不同或缺失的旧索引开增量会退回全量 |
| 召回 | `retrieve(index, query, top_k=6, top_n=3, alpha=0.6)` | `(raw, reranked)` |
| 拼接 | `build_context(hits, max_chars=600)` | `(text, citations)` |
| 问答 | `answer_with_rag(index, query, llm=None, ...)` | `RagAnswer`；检索阶段抛错不再外抛，返回「【检索暂时不可用】…」话术且不调 LLM |
| 图编排 | `build_graph(checkpointer=None, deps=None)` / `RagServiceAgent(deps).ask(q)` | state dict |
| 图检索 | `graph_retrieve(index, query, top_k=6, top_n=3, hops=2)` | `(hits, diag)` |

`RagDeps.retriever` 是可注入的：默认绑 `rag_retriever.retrieve`，换向量库或远程检索服务只改这一个字段。

## 四、调参口径（当前值都是量出来的，别凭感觉改）

| 参数 | 当前位置 | 当前值 | 依据 |
|---|---|---|---|
| `chunk_size` / `overlap` | `rag_retriever` | 180 / 60 | 180 字符约一块产品条目；60 重叠防断句式答案被腰斩。2026-12-19 分节后两篇 md 共 15 节，14 节整节 ≤ 180 直接成块，仅「2. MCP 是什么」（207 字符）切成 2 块 |
| `alpha`（重排） | `rag_retriever.rerank` | 0.6 | 型号/价格类问题靠字面，同义改写给向量留余量 |
| `top_k` / `top_n` | 两个检索入口 | 6 / 3 | 16 块（core）/ 33 块（全库）语料下 6 候选够覆盖，3 块进上下文不超预算 |
| `max_chars` | `build_context` | 600 | 3 块拼接严格 ≤ 600 字符（2026-12-16 修了截断多出 3 字符的偏差） |
| `min_score`（图） | `langgraph_rag_service.py` | 0.15 | 2026-12-19 复测（33 块）：真问题 top1 0.27~0.65，无关问题（天气 0.118 / 写诗 0.105 / 量子计算机 0.184）多在 0.10~0.18；少量噪声 0.156~0.184 会漏过阈值，偏松；发票 / 专票确实写在 PDF 手册里（0.31），不再算无关 |
| `MIN_SCORE`（GraphRAG） | `graphrag_min_demo.py` | 0.30 | 2026-12-19 复测（33 块）：无关问题最高 0.295（「怎么开电子专票」）、天气 0.122；能链上实体的真问题 0.304~0.711（低端「换新政策」0.304）；缝隙很窄，见技术债 #8 |
| 图增强权重 | `graphrag_min_demo.py` | 0.45 / 0.25 / 0.30 | 余弦 / 覆盖度 / 图邻近度（`1/(1+跳数)`），和为 1 |
| `hops` | `graphrag_min_demo.py` | 2 | 1 跳止于类别拿不到政策，2 跳才到售后块 |
| `retry`（embedding） | `rag_retriever.DashScopeEmbedder` | 3 次 / 0.5s 起 / 封顶 4s | 429、5xx、超时、网络错误可重试；400/401 永久错误不重试；退避 0.5 → 1.0 → 2.0 |

阈值全部放在**调用方**，不放库内部：同一份索引在不同业务下需要不同门槛，写死在库里就换不动。

## 五、三条入口

```bash
python rag_retriever.py            # 14 组离线断言 + 可选 --ask 真实问答
python langgraph_rag_service.py    # 14 组离线断言 + --ask
python graphrag_min_demo.py        # 23 组离线断言 + --compare 传统/图增强对照打印
```

三条都是 `python 文件名` 直接跑自测，不需要额外夹具；真实路径才读 `.env` 里的 `DASHSCOPE_API_KEY`（`import` 阶段不读）。

## 六、换库 / 换语料 checklist

**换向量库**（Chroma / FAISS / 远程服务）：

1. 只需要对齐 `VectorStore` 的四个动作：`add(chunks, vectors)`、`search(query_vector, top_k)`、`save(path)`、`load(path)`，属性 `dim`、`__len__`。
2. `build_index` / `retrieve` 不改；`RagDeps.retriever` 若要换到新库的检索，改 `default_deps()` 里的绑定。
3. 换库后**必须复跑** `rag_retriever.py` 的余弦一致性用例（当前自测里锁定了离线路径的排序结果）。

**换语料**：

1. 丢进 `data/knowledge/`，扩展名 `.md` / `.txt` 自动收；PDF 需要 `pypdf`（云主机 2026-12-14 起已装 7.3.1；语料里的 `after-sales-handbook.pdf` 是生成物，先跑 `python scripts/make_pdf_corpus.py`）。
2. 新语料先看 `load_knowledge_base()` 返回的 `skipped` 是不是空的。
3. 块数变化超过一倍时重估 `top_k`、`max_chars`，别沿用旧值。

## 七、实测基线（2026-12-19 云主机 Python 3.12.11 复测，分节切块后）

| 指标 | 值 |
|---|---|
| 自测基线语料（`CORE_DOCS`） | 2 个 md，`agent-guide.md` 8 块 + `product-catalog.md` 8 块 = **16 块**（2026-12-19 分节切块前为 22 块） |
| 全库语料（`load_knowledge_base`） | 3 篇 = md 16 块 + `after-sales-handbook.pdf` 17 块 = **33 块**（PDF 不入库，脚本重建） |
| 向量维度 | 离线 256（真实路径 1024） |
| 建索引耗时 | **0.0025s**（16 块离线）；全库 33 块 0.0059s |
| 单次检索耗时 | **0.0004s** |
| 命中基线（问「哪款键盘适合办公打字，多少钱」） | `product-catalog.md#1` 0.492 / `#2` 0.203 / `#3` 0.203 |
| `build_context` 实测 | ≤ 600 字符（预算 600，该问题 3 条引用拼出 564 字符；2026-12-16 修复前为 603） |
| PDF 分支实测 | `pypdf 7.3.1` 可解析，真实 PDF 文本 1239 字符，康熙部首已归一化（载入侧） |

## 八、已知技术债（截至 2026-12-19；已修项在表内标注）

| # | 问题 | 证据 | 影响 |
|---|---|---|---|
| 1 | ~~短块抢占 top1~~（**原证据 2026-12-19 分节切块后不复现**） | 旧证据（2 篇语料线性切块时「售后质保」`#0` 目录导语 0.340 高于真售后块 0.328）。2026-12-19 复测：「售后质保」top1 `product-catalog.md#7`（售后与配送说明）0.527；导语块 `#0` 在 CORE_DOCS 16 块下 0.180 排第 3，全量 33 块下 top3 是 `#7` 0.527 与 PDF 售后块 0.363 / 0.322，`#0` 不在 top3；22 条探针问题无一由导语块拿 top1。导语块仅在「外设目录 / 知识库介绍」这类元问题上登顶（本就是该答的） | 原抢答不复现 |
| 2 | ~~块内跨小节混杂~~（**已于 2026-12-19 修复**） | 旧：`#9` 块首挂「耳机支架」标题、正文是内胆包选购，`#8`/`#9` 都跨两节。现在 `chunk_text` 先按 `#` 标题硬切小节再在小节内切，自测 [1] 断言每块至多一个标题行且以所属标题开头；core 22 → 16 块。代表问题：旧「售后质保」top1 `#10` 0.512（标题挂「笔记本内胆包」）→ 新 `product-catalog.md#7`「售后与配送说明」0.527；旧「MCP 三种原语」top1 标题挂「2. MCP 是什么」→ 新即「## 3. MCP 三种原语」0.504 | 已消除（块首标题与正文一致） |
| 3 | `build_context` ±3 字符预算偏差（**已于 2026-12-16 修复**） | 修复前预算 120 实测 123、600 实测 603；现在截断时把 `...` 的 3 字符算进预算 | 已消除 |
| 4 | 无 MMR 去冗余 | 三条命中可来自同一小节 | 上下文预算被同义内容浪费 |
| 5 | ~~无增量入库~~（**已于 2026-12-17 修复**） | `build_index(..., index_path=..., incremental=True)` 按文档 sha256 指纹比对：没变的文档复用旧块与旧向量（零次 embedding），改了的只重embed该篇，删掉的移除；旧索引缺失 / 损坏 / 切块参数或向量化器不一致时退回全量重建并写进 `notes`。落盘 meta 记 `embedder` / `chunk_size` / `overlap` / `fingerprints`；2026-12-19 起加 `chunker: section-v2`，旧规则或缺失该字段的索引开增量会退回全量 | 已消除（未开 `incremental` 时行为与原来完全一致） |
| 6 | 实体消歧弱 | 「机械键盘」曾错链到 K87，已限制为「含字母数字才作别名」。2026-12-19 另修「类别种子到不了成员产品」：`graph_expand` 对类别种子补 1 跳逆向成员展开，否则「内胆包怎么选尺寸」只链到包类，产品块拿不到邻近度加分（0.222 对政策块 0.257，低于阈值被挡）；修后 0.372 回到 top1 | 型号类问题仍可能误链 |
| 7 | ~~失败即整轮抛错、无重试退避~~（**已于 2026-12-18 修复**） | `DashScopeEmbedder.embed` 每批请求包 `_retry_call`：408/425/429/500/502/503/504 与 `httpx.HTTPError`（超时/网络）归为 `TransientError`，按 `RetryPolicy` 0.5s→1.0s→2.0s 退避，默认 3 次；400/401 等永久错误当场抛不重试；`answer_with_rag` 检索阶段抛错降级为「【检索暂时不可用】…」且不调 LLM。生成侧 `chat_with_llm._do_chat_request` 原有 3 次固定 1s 重试未改动 | 已消除（embedding 重试用尽仍失败时由问答层兜底话术接住） |
| 8 | 新阈值缝隙窄 + GraphRAG 权重未按新块重调（**2026-12-19 新增，未修**） | 分节切块后 `MIN_SCORE=0.30` 两侧是 0.295（无关「怎么开电子专票」）与 0.304（真问题「换新政策」）；三分项权重 0.45 / 0.25 / 0.30 仍是按旧 22 块手调；「质保多久 / 顺丰几天到 / 发票怎么开」无实体可链，退回纯向量后 0.284~0.294，会被 GraphRAG 阈值挡下（`langgraph_rag_service` 的 0.15 能过） | 阈值余量小、无实体问题走不到生成；换语料或调权重要重量 |

PDF 检索增强（周检查点②）**已于 2026-12-14 补齐**：云主机装 `pypdf 7.3.1`，`scripts/make_pdf_corpus.py` 生成 2 页中文 PDF，解析后进索引（全库 3 篇 33 块，12/19 分节切块前为 39 块），康熙部首在载入侧归一化。本条为 2026-12-17 回填，原文“仍未验证”的表述已过时。
