# W5 周五：Human-in-the-loop，下单前人工确认中断节点

> 日期：2026-12-04（周五）｜阶段：第 5 周 LangGraph 工作流编排
> 产物：`langgraph_customer_service.py`（离线自测通过；分类 / 闲聊 LLM 注入假实现，未发起真实 HTTP、未读密钥）

## 一、今天解决什么

周四的三类分支（查单 / 推荐 / 闲聊）都能自动跑完，但「下单」是高风险动作，不能让模型或流程直接放行。今天补上 **Human-in-the-loop（人工在环）**：

- 新增下单意图 `order_create`，识别到明确购买 / 下单表达；
- 走到 `confirm_node` 时用 LangGraph `interrupt()` **中断等待人工确认**，图状态由 Checkpointer 保存；
- 外部拿到待确认摘要、做出审批后，用 `Command(resume=...)` 恢复：**批准**走占位下单，**拒绝**取消订单；
- 非批准表达一律按拒绝处理，避免默认放行。

## 二、核心做法

### 1. 中断与恢复：`interrupt` + `Command(resume=...)`

```python
from langgraph.types import Command, interrupt

def confirm_node(state):
    summary = f"待确认下单：{state['user_input'].strip()}"
    raw = interrupt({"action": "confirm_order", "summary": summary})
    decision = "approve" if str(raw).strip().lower() in _APPROVE_WORDS else "reject"
    return {"decision": decision, "order_summary": summary, "last_node": "confirm_node"}
```

- **首次执行到 `interrupt`**：图暂停，invoke 返回值带 `__interrupt__`；此时 `decision` / `reply` 尚未落盘，`get_state().next` 停在确认节点；
- **人工决策后恢复**：`graph.invoke(Command(resume=decision), config)`，节点从 `interrupt()` 处继续，`interrupt()` 返回 resume 传入的值；
- 中断 payload 可从 `graph.get_state(config).tasks[*].interrupts[*].value` 读回，门面封装成 `pending_interrupt(thread_id)`。

### 2. 批准 / 拒绝条件分流

```python
def route_confirm(state):
    return "approved_node" if state.get("decision") == "approve" else "rejected_node"
```

- `approved_node`：经 `tool_executor` 调占位下单工具 `create_order`，登记占位订单号；
- `rejected_node`：返回取消文案，**不调用任何下单工具**；
- 两个分支都回到 `finalize` 记一轮问答。

### 3. 占位下单工具（本地，未接库存 / 支付）

`create_order` 与周四的 `recommend_products` 一样按 `tools.Tool` 风格注册进 `TOOL_REGISTRY`，幂等补注册；内部用 `uuid` 生成 `SO-PENDING-xxxxxx` 占位订单号，只返回文本，不碰真实库存、支付或订单表。

### 4. 图结构（下单分支）

```
START → normalize → classify ┬─ order_node    → finalize → END
                             ├─ product_node  → finalize → END
                             ├─ chat_node      → finalize → END
                             └─ confirm_node ─┬─ approved_node → finalize → END
                                              └─ rejected_node → finalize → END
```

状态新增：`decision`（approve / reject，中断等待期间未落盘）、`order_summary`（待确认摘要）。

### 5. 关键词兜底的收窄教训

下单关键词最初用了裸单字「订」，结果「最近的**订**单」被误判成下单意图。兜底关键词要避免过宽的单字：改为 `下单 / 购买 / 买 / 拍 / 预订 / 订一台 / 来一台 / 我要买`，`订单` 仍归查单意图。

## 三、离线自测结论（`python langgraph_customer_service.py`）

| # | 用例 | 断言 | 结果 |
|---|---|---|---|
| 1 | 查单 `SO-20261101` | `get_order` 观察含「张伟 / 329.00」 | 通过 |
| 2 | 无单号「看看最近订单」 | 走 `list_orders` 列近期 5 单 | 通过 |
| 3 | 推荐「键盘」 | 走 `recommend_products`，回复含 K87 | 通过 |
| 4 | 新线程「你好」 | 闲聊隔离，假 LLM 应答 | 通过 |
| 5 | 未知单号 `SO-00000000` | 返回「未找到」，不崩溃 | 通过 |
| 6 | 分类器返回 `None` | 降级关键词，`source=keyword` | 通过 |
| 7 | 快照读回 `t1` | `turns=3`，历史 6 条 | 通过 |
| 8 | 下单「我要买一把机械键盘」 | 命中 `order_create`，返回 `__interrupt__`，payload 摘要含键盘 | 通过 |
| 9 | 中断后 `resume("approve")` | `decision=approve`，走 `approved_node`，回复含占位订单号 | 通过 |
| 10 | 另一线程 `resume("reject")` | `decision=reject`，走 `rejected_node`，回复「未创建」，无下单工具调用 | 通过 |

中断期间快照校验：`decision`、`reply` 均未落盘，图停在确认节点等待恢复。

## 四、边界与遗留

- **下单是本地占位**：`create_order` 只生成占位订单号，未接真实库存、支付、订单创建；批准后的履约链路留待后续。
- **真实 LLM 端到端本轮仍未验证**：分类 / 闲聊走假实现；默认真实路径代码已接通，未在有网环境跑真实模型。
- 人工决策由外部 `resume` 传入；当前没有接审批台 / 消息通知，生产场景需补「待确认推送给人、人回填决策」的交互。
- `.env` 密钥只在 `chat_with_llm` 内读取，不写进脚本、笔记或提交记录；本轮脚本无密钥字面量。
- 周六排期：对照《LangGraph 开发 AI Agent 实践》对应章节，补全条件分支与异常回退；周日整理 + 画状态流程图入 README。

## 五、一句话复盘

HITL 的本质是**把一段高风险动作从自动链路里摘出来，用中断把控制权交还给人**：`interrupt` 暂停并把待确认上下文存进 Checkpointer，`Command(resume=...)` 带着人的决策回来继续；流程默认停住等审批，只有明确批准才执行，拒绝和异常都不走下单工具。