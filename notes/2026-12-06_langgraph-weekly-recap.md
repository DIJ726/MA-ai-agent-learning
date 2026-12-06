# W5 周日：本周整理 + LangGraph 状态流程图入 README

> 日期：2026-12-06（周日）｜阶段：第 5 周 LangGraph 工作流编排（收尾）
> 产物：`README.md`（内嵌 Mermaid 状态流程图）；回归既有 `langgraph_customer_service.py` 离线自测 13 例通过，本轮未改动业务代码。

## 一、今天做什么

按排期「整理 + 画架构图；提交 + 架构图入 README」收尾本周：

- 盘点 W5 逐日产物，核对两条 W5 检查点；
- 对照远程 `langgraph_customer_service.py` 的真实节点、固定边、条件边，画出一张状态流程图；
- 新建 `README.md`，把流程图、目录结构、运行方式与检查点对照入库。

## 二、W5 逐日产物回顾

| 日期 | 主题 | 产物 |
|---|---|---|
| 周一 | State / Node / Edge 概念，跑通官方最小图 | `langgraph_min_graph.py` |
| 周二 | 条件路由 `conditional_edges`，意图识别 → 分流骨架 | `langgraph_intent_routing.py` |
| 周三 | Checkpointer 持久化，客服工作流主脚本 | `langgraph_customer_service.py`（同线程累积 / 跨线程隔离 / 快照读回） |
| 周四 | 节点接 LLM + 工具，查订单 / 推荐产品 | 分类 LLM（可降级关键词）+ MCP 查单 + 本地推荐 + 闲聊 LLM |
| 周五 | Human-in-the-loop，下单前人工确认中断 | `interrupt()` + `Command(resume=...)`，批准占位下单 / 拒绝取消 |
| 周六 | 补全条件分支与异常回退 | 空输入 `empty_node` 分支；`_safe_invoke` 工具异常兜底；下单失败不误报 |

## 三、检查点对照

- [x] **客服工作流跑通（意图路由 + 工具调用 + 人工确认）**：回归自测 13 例通过，覆盖查单 / 列单 / 推荐 / 闲聊隔离 / 未知单号 / 分类降级 / 快照持久化 / 下单中断 / 批准 / 拒绝 / 空输入 / 查单异常 / 下单失败兜底。
- [x] **一张 LangGraph 状态流程图**：以 Mermaid 文本图写入 `README.md`，节点与边严格对齐代码中的 `add_edge` / `add_conditional_edges`：

  ```
  START → normalize →(空?)→ empty_node ┐
                       └→ classify →(意图)→ order / product / chat ┐
                                          └→ order_create → confirm_node
                                              →(批准) approved_node ┐
                                              →(拒绝) rejected_node ┘
  以上各分支 → finalize → END
  ```

> 图用 Mermaid 文本而非 PNG：走 GitHub 连接器的二进制图片通道历史上不可靠，文本图可随仓库直接入库、在 GitHub 页面直接渲染；节点 / 边以源码为准，未凭记忆画图。

## 四、回归与核验

- `python langgraph_customer_service.py`：13 例断言通过，末尾输出「客服工作流自测通过」；
- `py_compile` 通过；本轮仅新增 `README.md` 与本笔记，未改业务代码；
- 脚本 / 笔记 / README 无密钥字面量，`.env` 仍被 `.gitignore` 排除。

## 五、边界与遗留（延续本周）

- **真实 LLM 端到端未验证**：分类 / 闲聊走离线假实现；默认真实路径代码已接通，未在有网环境跑真实模型。
- **下单仍是占位**：`create_order` 只生成占位订单号，未接库存 / 支付 / 订单创建；推荐为本地静态目录。
- **工具异常仅文本兜底**：未接自动重试、人工坐席降级或排队队列。
- **本地 Windows 副本落后**：本周周五、周六改动在云副本完成并推远程；本地 `E:\VSagent\DY` 工作树与历史停在周四，且本机到 GitHub 的 HTTPS fetch / push 受限，后续联网环境需先 `git pull` 对齐，不要在旧树上直接改。
- 早期 MCP Inspector 截图仅存本地，未入库。

## 六、下周预告（W6：CrewAI 多智能体 + RAG）

- 多智能体分工 / 协作骨架；检索增强生成（知识库检索 + 生成回答）；
- 进场前先核对本地 / 远程仓库对齐到最新 `main`，再装 W6 依赖。

## 七、一句话复盘

状态机图要先落到**源码的边与节点**上再画，避免图与实现脱节；收尾日把「跑通」和「有图」两条检查点逐条勾掉，遗留边界如实记下，不在周末硬赶未验证的进度。
