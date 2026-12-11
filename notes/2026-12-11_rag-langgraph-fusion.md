# 第 6 周周五：RAG + LangGraph 融合（检索作为一个节点）

> 2026-12-11（周五）。计划原文第 6 周第 103 行：
> 学习待办「RAG + LangGraph 融合（检索作为一个节点）」，编码待办「客服 Agent 挂上 RAG 检索」。
> 产物：`langgraph_rag_service.py`（14 组离线断言 + `--ask` 真实入口）。

## 〇、口径说明（先讲清楚今天怎么跑的）

- 编码与离线自测在**云主机**（venv `.venv-langgraph`，Python 3.12.11，langgraph 1.2.24）完成；
  上午 Windows 桌面在改完第一版后掉线，之后的调试、自测、回归都换到云主机跑。
- 云主机 `.env` 是空键占位，所以**真实 LLM 端到端没在云上跑**：`--ask` 走的是
  「检索正常 + 生成兜底」分支（已实测，见第六节）。真实 embedding / 真实模型这条
  只有等桌面恢复后补，**本文不把兜底当成功回答**。
- 计划里周四「接入产品知识库 PDF」仍只有 md 语料、两个环境都没装 `pypdf`，
  PDF 解析依旧未验证——这一项挂到周日检查点一起交代。

## 一、学习要点：为什么「检索做成节点」不是换个写法而已

周四的 `answer_with_rag(index, query)` 是一条直线：进去、出来、中间发生了什么只能靠
返回的 `RagAnswer` 事后看。把它拆进图之后，多了三样东西：

1. **中间状态可观测**：`retrieve_node` 先把 `retrieved / context / citations / candidate_count`
   写进 state，`answer_node` 才去调模型。不花一次模型调用就能 `snapshot()` 看「召回了什么」，
   排错从「猜模型为什么不答」变成「看候选分数」。
2. **未命中不再花钱**：`route_retrieve` 条件边判断 `retrieved` 是否为空，
   空则直接进 `no_hit_node` 出话术，**不调 LLM**。周四函数里的 `if not hits: return ...`
   在图上的等价写法就是一条条件边，但可以独立测试（自测第 7、11 组断言 LLM 调用 0 次）。
3. **检索器可换**：`RagDeps.retriever` 是注入的。今天用 `rag_retriever.retrieve`，
   以后换 chroma / faiss / 远程检索服务只改这一处；离线测试也能确定性地造
   「空召回」「检索抛异常」，不必靠语料碰运气。

代价也说清楚：state 里多存一份 `context`（几 KB）；节点拆细后链路变长，
一轮多一次状态写。对这个规模（22 块）不值得纠结，块数上万时要注意状态体积。

## 二、链路与状态

```text
START → normalize → route_empty ─┬─ empty_node ────────────────────────┐
                                 └─ classify → route_by_intent ─┬─ retrieve_node → route_retrieve ─┬─ answer_node ─┤
                                                               ├─ order_node ────────────────────┼───────────────┤
                                                               └─ chat_node ─────────────────────┴───────────────┴→ finalize → END
                                                                                                └─ no_hit_node ──┘
```

状态字段（`RagServiceState`）：`user_input / normalized / intent / classify_source /
retrieved / candidate_count / context / citations / retrieve_error / reply / last_node /
route_note / llm_calls / history / turns / steps`。

两个和 W5 踩坑有关的细节，这次直接照抄经验：

- `steps` 与 `llm_calls` 在 `normalize_node` 里**清零**。LangGraph 默认 reducer 是覆盖合并，
  不在首节点重置就会把上一轮的链路叠上来（自测第 12 组断言 `steps.count('normalize') == 1`）。
- 每轮 `invoke` 只传 `user_input`，`history / turns` 从快照恢复后再累积。

## 三、相关度阈值怎么定（有实测，不是拍脑袋）

`VectorStore.search` 永远返回 top_k，哪怕全不相关——这是检索层的正确行为。
「够不够格回答」是业务判断，所以阈值放在 `retrieve_node`，默认 `min_score = 0.15`。
这个数是在云主机离线向量（`hashing-ngram-256`，alpha=0.6 重排）上量出来的：

| 问句 | 重排最高分 |
|---|---|
| 扩展坞能外接双屏吗 | 0.508 |
| 鼠标是蓝牙的吗 | 0.465 |
| 显示器支架承重多少 | 0.456 |
| 退货运费谁承担 | 0.423 |
| 售后质保多久 | 0.353 |
| K87 键盘多少钱 | 0.299 |
| 发货用什么快递，多久到 | 0.183 |
| 老板在吗（寒暄） | 0.175 |
| 今天上海天气怎么样 | 0.096 |
| 你们支持开专票吗，税率多少 | 0.092 |

真实问题 0.18~0.51，无关问题 0.09~0.10，0.15 落在缝里。**这是对哈希词面向量调的，
换真实 embedding 必须重测**，别把 0.15 当线上结论。

## 四、四类兜底边界（都在自测里断言过）

| 情况 | 节点 | route_note | 行为 |
|---|---|---|---|
| 检索到合格资料 | answer_node | 空 | 调 LLM，答案带 [编号] 引用 |
| 空召回 / 全被阈值挡下 | no_hit_node | `no_hit` | **不调 LLM**，回「没检索到 + 建议补型号或转人工」 |
| 检索层抛异常 | no_hit_node | `retrieve_error` | 回「检索暂时不可用」，不带堆栈 |
| 生成抛异常 | answer_node | `llm_error` | 回「【LLM 暂时不可用】」+ 原始检索资料 |
| 生成空串 | answer_node | `empty_answer` | 回「【空回复】」+ 原始检索资料 |
| 空输入 | empty_node | `empty_input` | 不分类、不检索、不调模型 |

订单分支复用 W4 的 MCP `get_order`，工具抛异常回「查单暂时不可用」，不误报查到订单。

## 五、离线自测（14 组，云主机全过）

```text
[1]  建索引 2 篇 / 22 块 / hashing-ngram-256
[2]  知识库问答：命中 3 块，引用 3 条（context 含 329.00 与 [1]）
[3]  链路 normalize → classify → retrieve → answer → finalize
[4]  阈值 0.15 过滤后保留 3 / 候选 3 条（top_n=3）
[5]  订单分流 → order_node，不走向量检索
[6]  无单号 → 提示补单号，不打工具
[7]  空检索器 → no_hit_node，LLM 调用 0 次
[8]  检索抛异常 → no_hit_node / retrieve_error，图不崩
[9]  生成抛异常 → 回「【LLM 暂时不可用】」+ 原始资料
[10] 生成空串 → 回「【空回复】」+ 原始资料
[11] 无关提问：正常分流→chat_node；强制走知识库→3 条候选全部低于 0.15，LLM 0 次
[12] 持久化 t1：turns=2、history=4 条、steps 不跨轮累积
[13] 空输入 → empty_node，LLM 0 次
[14] 拼接预算 120 字符：context 123（默认 603），引用 1 条
```

回归：`rag_retriever.py`、`langgraph_customer_service.py`、`crew_agent_tooluse.py`、
`crew_review_rework.py`、`crew_min_crew.py`、`tools.py`、`memory.py` 全部通过，未改任何既有文件。

## 六、真实默认依赖路径（云主机无密钥，只验到兜底）

`python langgraph_rag_service.py --ask 'K87 键盘售后质保多久？'`：

```text
知识库：2 篇 / 22 块 / hashing-ngram-256
链路：normalize → classify → retrieve → answer → finalize
命中 product-catalog.md#0 score=0.340312
命中 product-catalog.md#10 score=0.328237
命中 product-catalog.md#1 score=0.243281
（备注：llm_error）        ← 无 DASHSCOPE_API_KEY，生成节点抛 RuntimeError 后兜底
```

**这轮暴露了一个真实缺陷**：问「售后质保」，排第一的是 `#0`（文档标题 + 导语那段），
真正的售后段 `#10` 只排第二。原因是 `#0` 很短、词面覆盖度高，哈希向量在短块上容易占便宜。
现在 top3 里正好都进来了所以不影响答案，但块数一多，这种「短块抢占」会挤掉正确块。
修法是给块加长度惩罚或在重排里加 `heading` 权重，**今天没做，记进遗留**。

## 七、遗留与明天（周六）

遗留：
1. 真实 embedding（DashScope 1024 维）+ 真实 LLM 的端到端，本轮未验证，等桌面恢复补跑。
2. 短块抢占：`#0` 导语块排到第一位，重排缺长度惩罚 / 标题权重。
3. 阈值 0.15 只对离线哈希向量有效，换真 embedding 要重新量。
4. 索引仍是一次性全量构建，无增量更新；`data/rag_index.json` 落盘能力有但没生成产物。
5. PDF 语料仍未验证（无 `pypdf`），周四的「接 PDF」这一项继续挂着。

周六（计划第 104 行）：GraphRAG 概念扫盲（加分项，GitHub microsoft/graphrag 跑示例），
编码待办是「记录 GraphRAG 与传统 RAG 差异」——静态文档 + 对照表，不引入重依赖。
