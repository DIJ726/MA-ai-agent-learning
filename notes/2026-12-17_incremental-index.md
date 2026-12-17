# 2026-12-17（周四）RAG 增量入库：按文档指纹复用旧向量

> W7 周四。桌面仍离线，桌面上「制定八周学习计划_2026-11-07_20-15.md」读不到，
> 不猜 W7 主题，继续关 `docs/rag-module.md` 第八节里量化过的技术债 #5「无增量入库」。

## 一、为什么做

- `build_index` 以前每次调用都把全部文档重新切块、重新调 embedding：22 块无感，语料上千块后启动变慢，接真实 DashScope 还要按条数花钱。
- 仓库里 `VectorStore.save / load` 早就存在，`build_index` 也有 `index_path` 参数，但只落不用，`data/rag_index.json` 从未真正发挥缓存作用。
- 增量入库的难点不在「少算几篇」，在**判断哪篇能复用**以及**不能复用时别静默错下去**。

## 二、改法

- **指纹**：`_doc_fingerprint(text)` = 原文 UTF-8 的 sha256。正文改一个字指纹就变。
- **落盘 meta**：`VectorStore.save(path, meta=None)` 把 `embedder`（名字/维度签名）、`chunk_size`、`overlap`、`fingerprints`（每篇文档指纹）写进同一个 JSON；新增 `load_with_meta(path)` 返回 `(库, meta)`，`load(path)` 旧读法不变（丢弃 meta）；旧文件没有 `meta` 字段时读出空 dict。
- **增量分支**：`build_index(..., index_path=..., incremental=True)`：
  - 文档指纹与旧 meta 一致且在库里 → 复用旧块与旧向量，**一次 embedding 都不调**；
  - 指纹变了 / 新文档 → `drop_doc` 删旧块，只对这篇重新切块、embedding、入库；
  - `documents` 里已没有的旧文档 → `drop_doc` 移除；
  - `notes` 记一行「增量索引：复用 N 篇，重建 M 篇，移除 K 篇」。
- **退回全量**：旧索引缺失以外的三种情况明确退回全量重建并把原因写进 `notes`：旧索引没有指纹（旧版本写的）、`embedder` 签名不同、`chunk_size/overlap` 不同、向量维度不同、索引文件损坏（JSON 读不出 / 结构不对）。
- **兼容**：默认 `incremental=False`，不传 `index_path` 或不传 `incremental` 的旧调用行为与原来完全一致；`VectorStore` 新增 `doc_ids / doc_chunk_count / drop_doc` 三个小方法。

## 三、自测（`rag_retriever.py` 10 → 13 组）

- `[11]` 带 meta 的索引往返一致；把 meta 字段删掉模拟旧格式索引，`load_with_meta` 读出空 dict 且条数不变。
- `[12]` 用子类 `CountingEmbedder` 统计 `embed` 调用：
  - 首建（无旧索引）全量 embed 一次，22 块；
  - 同一批文档再建，embedding 调用 **0 次**，`notes` 含「复用 2 篇，重建 0 篇，移除 0 篇」，逐块顺序一致；
  - 给 `product-catalog.md` 末尾加一个新小节「便携支架 Z1」再增量：只 embed 该篇 **12 块**（原 11 + 1），未改的 `agent-guide.md` 沿用，且 chunk_id / 正文 / 向量与全量重建逐块一致；
  - 删掉 `agent-guide.md` 再增量：embedding 0 次，库里只剩 `product-catalog.md`，条数与全量一致。
- `[13]` 退回全量：`chunk_size=120/overlap=40` → `notes` 含「切块参数不同…退回全量重建」；改 `embedder.name` → 「向量化器不同…」；写坏一个 `{not json` 的索引文件 → 「无法读取…」；三种情况都全量 embed 且条数完整。

## 四、前后对照

| 场景 | 改前 | 改后 |
|---|---|---|
| 重复建同一批文档 | 每篇每块都重新 embed | 增量模式 embed 0 次，块/向量逐块一致 |
| 只改一篇 | 全库重 embed | 只 embed 改动篇（实测 12 块） |
| 删一篇 | 只能删索引文件重来 | `drop_doc` 移除，余下文档零调用 |
| 换切块参数 / 换 embedding 模型 | 无感知（每次都全量，碰巧对） | 显式退回全量，`notes` 写明原因 |
| 索引文件损坏 | 读的时候才崩 | 增量路径捕获后全量重建，不中断 |

## 五、几条原理

- **缓存命中靠指纹，不靠时间戳**：mtime 会因拷贝、git checkout 漂移；内容 sha256 才是「文档真的没变」。
- **缓存失效条件要和计算条件同源**：向量依赖 embedder + 切块参数，所以这两项必须进 meta 一起比对，否则会拿 180 字切块的向量配 120 字切块的索引。
- **复用不等于重算会不一样**：自测不只断言「调用少了」，还断言增量产物与全量重建逐块一致，防止旧向量和新逻辑悄悄分叉。
- **兜底分支都要有可见输出**：增量是优化，退回全量是正确性底线，原因写进 `notes` 而不是吞掉。

## 六、改了哪些文件

- `rag_retriever.py`：`VectorStore` 新增 `doc_ids / doc_chunk_count / drop_doc`，`save` 加可选 `meta`，新增 `load_with_meta`；新增 `_doc_fingerprint / _embedder_signature / _incremental_blocker`；`build_index` 加 `incremental=False` 分支与落盘 meta；自测新增 `[11]~[13]`。
- `README.md` / `docs/rag-module.md`：W7 进度加 12/17；技术债 #5 标为已修，签名表补 `incremental` 与 `save/load_with_meta`；顺手把 docs 里 12/13 留下的过时段落「PDF 检索增强仍未验证」回填为 12/14 已补齐。
- 本笔记。

## 七、回归

`rag_retriever.py` 13 组全过；其余 6 个脚本全过（`langgraph_rag_service` / `graphrag_min_demo` / 三个 crew / `langgraph_customer_service`）。`rag_retriever` 旧 `[1]~[10]` 打印数字全部不变。真实 DashScope embedding 的增量未验证（云主机 `.env` 空键），只验证了离线 HashingEmbedder 路径。

## 八、遗留

- `incremental=True` 需要调用方显式开启（`ask_cli` / `langgraph_rag_service` 默认仍全量建库，索引文件也没生成）；要默认用上得让入口决定把 `data/rag_index.json` 落到哪里并接受它是生成物不入库。
- 无 MMR 去冗余：今天探针试过 lam=0.7 的 MMR，会把「哪款键盘适合办公」的第二个键盘产品块（余弦 0.8）当成冗余压掉，换进 PDF 块——对选购类问题是变差，需要更细的判据，今天没动。
- 短块抢占 top1（`#0` 目录导语）、块内跨小节混杂（`#9`）仍在（见 `docs/rag-module.md` 第八节）。
- W7 计划原文仍未读到；真实 LLM / embedding 端到端仍未验证；W6 检查点③ 博客仍未发布（需本人账号）。