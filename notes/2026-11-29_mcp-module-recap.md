# 学习笔记 · 周日 11/29 — MCP 模块整理 + 周复盘（第 4 周）

> 今天任务：整理 MCP 模块，写博客《给 Agent 接上数据库：MCP 实战》，提交代码并发布博客。
> 本周主题：MCP 协议 + 工具封装。

---

## 一、模块职责清单（对照磁盘代码核对）

| 文件 | 周次 | 职责 | 对外暴露 |
|------|------|------|----------|
| `mcp_hello_server.py` | 周一 | 入门 MCP Server，跑通 SDK 与传输 | 工具 `greet` / `add`，HTTP 8767 |
| `mcp_order_server.py` | 周二 | 查 SQLite 订单表的 Server | 工具 `get_order` / `list_orders`，HTTP 8768 |
| `mcp_client.py` | 周三 | Client 发现与调用封装 | `discover_tools` / `call_tool`，内存 + HTTP |
| `mcp_knowledge_server.py` | 周四 | 知识库 Resource + Prompt | 2 Resource、2 Prompt，HTTP 8769 |
| `mcp_db_tool.py` | 周五 | 订单 MCP 工具桥接进 Agent 注册表 | `register_mcp_order_tools`，同步包裹异步 |
| `tools.py` | W3 | Agent 工具定义层 | `Tool` / `TOOL_REGISTRY` / `execute_tool` |
| `min_agent.py` | W3 | ReAct 循环 | Thought → Action → Observation |

端口分配：hello 8767、order 8768、knowledge 8769，互不冲突。

## 二、本周知识主线

1. **角色分工**：Server 封装能力不碰模型；Client 住在 Host 里按协议发现/调用；Host（Agent）决定调谁、传什么。
2. **三类暴露物**：Tool（可执行动作）、Resource（可读数据）、Prompt（可复用消息模板）。
3. **两种传输**：内存直连（测试夹具）与 streamable-http（本地端口）。
4. **桥接衔接**：Agent 只认进程内工具注册表；MCP 是异步协程，用 `_run_async` 包成同步 func，异常兜成错误文本。
5. **注册时机**：先注册 MCP 工具，再实例化 Agent（工具清单是注册表快照）。

## 三、本轮验证结果（离线自测，假 LLM，不消耗真实 token）

- `mcp_order_server.py test`：种子查询通过；`list_orders(status=已完成)` 2 单；不存在单号返回「未找到」。
- `mcp_client.py test`：发现 2 工具，`get_order(SO-20261101)` → 张伟 / 机械键盘 K87 / ¥329.00 / 已完成。
- `mcp_db_tool.py test`：ReAct Agent 两轮轨迹——Action `get_order` → Observation 订单文本 → Final Answer；`calculator` 未被污染。

## 四、W4 检查点核对

- [x] **有自己的 MCP Server（查数据库）+ 能被 Agent 调用**：`mcp_order_server.py` 查 SQLite，经 `mcp_db_tool.py` 桥接进 ReAct Agent，离线轨迹验证通过。
- [ ] **MCP 调用链路截图存档（README/Demo 用）**：**未达成**。Inspector 因 npm registry 限速未能安装启动；当前仅有 Client 控制台文本存档 `docs/mcp-call-chain-2026-11-28.txt`，交互截图遗留。

## 五、遗留与边界

- Inspector 截图：网络恢复后按笔记 `2026-11-28_mcp-inspector.md` 第六节命令启动，截图存 `docs/screenshots/`。
- 真实 LLM 端到端查库对话未跑（本轮离线假 LLM 验证链路）。
- 知识库 PDF resource 为空 blob：`data/knowledge/agent-guide.pdf` 暂缺，venv 未装 PDF 库。
- 博客草稿：`blog/2026-11-29_mcp-agent-database.md`，发布前删草稿备注、补配图。

## 六、下周预告（W5）

按计划进入下一阶段；本周 MCP Server / Client / 桥接三层已具备基础，后续可在此之上扩展更多工具与真实联调。
