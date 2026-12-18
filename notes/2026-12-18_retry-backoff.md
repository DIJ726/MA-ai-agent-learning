# 2026-12-18（周五）RAG 失败重试退避：只重试瞬时错误，检索失败降级不抛错

> W7 周五。桌面仍离线，桌面上「制定八周学习计划_2026-11-07_20-15.md」读不到，
> 不猜 W7 主题，继续关 `docs/rag-module.md` 第八节里量化过的技术债 #7「失败即整轮抛错、无重试退避」。

## 一、问题在哪

- `DashScopeEmbedder.embed` 每个批次只 `httpx.post` 一次：遇到 429 限流、503 繁忙或一次读超时就直接抛 `RuntimeError`，没有第二次机会。
- `answer_with_rag` 只把 **LLM 调用** 包在 try 里；前面的 `retrieve`（内部就要调 embedding）抛错会原样向上冒，整轮问答被一粒网络抖动打断。
- 重试不是越多越好：400 / 401 这类永久错误重试多少次都一样，白等还费时间；所以要先分清「瞬时」和「永久」。

## 二、改法（`rag_retriever.py`）

- **`TransientError(RuntimeError)`**：可重试的瞬时错误（限流、超时、5xx、网络抖动）。继承 `RuntimeError`，原来 `except RuntimeError` 的兜底分支无需改。
- **`RetryPolicy` dataclass**：`attempts=3`、`base_delay=0.5`、`max_delay=4.0`、`sleep=time.sleep`（可注入）。
  `delay_for(n) = min(max_delay, base_delay * 2^(n-1))` → 第 1 次失败等 0.5s，第 2 次等 1.0s，第 3 次等 2.0s。
- **`_retry_call(fn, policy)`**：只对 `TransientError` 重试；别的异常当场抛。次数用尽后抛 `TransientError('重试 3 次仍失败：…')`，末次失败后不再空等。
- **`DashScopeEmbedder`**：新增 `retry: RetryPolicy` 与 `transport`（默认 `httpx.post`，自测注入假 HTTP）。每批请求走 `_post_batch`：
  - `httpx.HTTPError`（含超时 / 网络错误）→ `TransientError`；
  - 状态码 408 / 425 / 429 / 500 / 502 / 503 / 504 → `TransientError`；
  - 其余 ≥400（400、401、404…）→ 直接 `RuntimeError`，不重试；
  - 批与批之间互不影响，只重试失败的那一批。
- **`answer_with_rag`**：`retrieve` 包进 try，失败返回「【检索暂时不可用】…；本次未调用 LLM，请稍后重试。」，`notes = '检索失败降级：未调用 LLM'`，不调 LLM、不加引用。
- **没动的**：生成侧 `chat_with_llm._do_chat_request` 原本就有 `@retry(attempts=3, delay=1.0)`（固定 1s，不在此次范围）；`HashingEmbedder` 离线纯计算不会失败，不加重试。

## 三、自测（`rag_retriever.py` 13 → 14 组）

- `[14]` 用注入的 `sleep=slept.append` 记录等待（离线零等待）与假 `transport`：
  - 429 → 503 → 200：第 3 次成功，调用 3 次，等待 `[0.5, 1.0]`；
  - 400：调用 1 次、等待 `[]`，抛 `RuntimeError` 且**不是** `TransientError`；
  - 连续 429：调用 3 次、等待 `[0.5, 1.0]`（末次失败后不再睡），抛 `TransientError` 且含「重试 3 次仍失败」；
  - 首次 `httpx.ReadTimeout`：重试 1 次成功，等待 `[0.5]`；
  - 注入一个必抛 `TransientError` 的 `DownEmbedder` 走 `answer_with_rag`：回答以「【检索暂时不可用】」开头、LLM 调用 0 次、引用为空；换回正常索引后再问仍正常回答。
- `[1]~[13]` 输出与 12/17 完全一致（22 条 / 256 维，top1 `agent-guide.md#9` 0.388372 等）。
- 回归：`langgraph_rag_service.py`、`graphrag_min_demo.py`、`crew_min_crew.py`、`crew_review_rework.py`、`crew_agent_tooluse.py`、`langgraph_customer_service.py` 全部 exit 0；`import` 正常。

## 四、顺带更新

- `docs/rag-module.md`：文件行数 / 三条入口组数（14 / 14 / 23）/ 六节「PDF 当前未装」过期表述更新；第七节基线按 12/18 复测重写；签名表补「重试」行，调参表补 `retry`；技术债 #7 标已修。
- `README.md`：W7 进度加 12/18 一条，技术债行注明 12/18 修复。
- 实测复测（云主机 Python 3.12.11）：22 块建索引 0.0035s、单次检索 0.0005s；全库 3 篇 39 块（md 22 + PDF 17）；`pypdf 7.3.1` 可解析，PDF 文本 1239 字符。

## 五、没做 / 留给以后

- 真实 DashScope 限流下的端到端重试未验证（云主机 `.env` 无密钥），只验证了假 HTTP 路径。
- 技术债 #1 短块抢占 top1 的旧证据（问「售后质保」`#0` 0.340 高于 `#9` 0.328）是加 PDF 之前的 2 篇语料；今天 3 篇语料下「售后质保」top1 已是 `product-catalog.md#10` 0.512，`#0` 掉到第 3（0.247）。#1 是否仍复现未再单独确认，暂不标已修。
- 技术债 #2 块内跨小节混杂（`#9`）仍在：要改 `chunk_text` 按小节硬切，会改动两套模块 ~40 条已量化断言，今天没动。
- 技术债 #4 MMR（12/17 探针表明 `lam=0.7` 会误伤选购问题）、#6 实体消歧弱仍在。
- W7 计划原文仍读不到；W6 检查点③博客发布仍待本人操作。