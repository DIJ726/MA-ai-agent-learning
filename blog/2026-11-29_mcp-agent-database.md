# 给 Agent 接上数据库：MCP 实战

> 博客草稿 · 2026-11-29 · 第 4 周学习产物
> 目标平台：掘金 / 知乎（发布时任选其一）。本文基于本人 8 周 AI Agent 学习计划第 4 周的真实练习代码整理，仓库 `E:\VSagent\DY`，远程 `DIJ726/MA-ai-agent-learning`。

---

## 引子

前几周手写了一个最小 ReAct Agent：它能思考、能选动作、能调本地计算器，但工具都硬编码在进程里。一个现实问题随之而来——**怎么让 Agent 标准化地接外部能力**，比如查数据库、读知识库，而不是每接一个数据源就改一遍 Agent 主体？

这周学的 MCP（Model Context Protocol）就是来解决这件事的：把外部能力包装成标准的 Server，Agent 所在的 Host 通过 Client 按协议去发现和调用。这篇文章记录我从零写一个「查 SQLite 订单表」的 MCP Server，再把它接进 ReAct Agent 的完整过程，包括模块划分、同步接异步的衔接，以及踩过的坑。

> 说明：本周代码用 Python `mcp` SDK（2.3.0）跑通内存直连与本地 HTTP 两种方式；文中自测均为离线假 LLM，不消耗真实 token。

## 一、先搞懂角色：Client / Server / Host

MCP 把一次能力调用拆成三方：

| 角色 | 谁来当 | 职责 |
|------|--------|------|
| **Server** | 我们写的服务端 | 把数据库查询、知识库读取等能力注册成标准工具/资源/提示，不直接和模型对话 |
| **Client** | 住在 Host 里的协议客户端 | 连接 Server，`list_tools` 发现能力、`call_tool` 发起调用 |
| **Host** | Agent / IDE / 聊天应用 | 决定调哪个工具、传什么参数，把 Client 拿回的结果填进上下文 |

Server 对外暴露三类东西：

- **Tool**：可执行的动作（查一单、筛一批订单），有名称、描述、参数 schema；
- **Resource**：可读取的数据（知识库文本、PDF 二进制）；
- **Prompt**：可复用的消息模板（知识库问答、客户点评）。

## 二、本周模块全景

| 文件 | 角色 | 暴露项 | 传输 / 端口 |
|------|------|--------|-------------|
| `mcp_hello_server.py` | 入门 Server | 工具 `greet(name)`、`add(a, b)` | stdio / HTTP `127.0.0.1:8767` |
| `mcp_order_server.py` | 订单库 Server | 工具 `get_order(order_id)`、`list_orders(customer, status, limit)` | stdio / HTTP `8768`，底层 SQLite `data/orders.db` |
| `mcp_knowledge_server.py` | 知识库 Server | Resource `knowledge://agent-guide`、`knowledge://agent-guide.pdf`；Prompt `knowledge_qa(topic)`、`order_insight(customer)` | HTTP `8769` |
| `mcp_client.py` | Client 封装 | `discover_tools(client)`、`call_tool(client, name, arguments)` | 内存直连 / HTTP |
| `mcp_db_tool.py` | 桥接层 | 把订单 MCP 工具适配进 Agent 的工具注册表 | 内存直连订单 Server |
| `tools.py` | Agent 工具层 | `Tool` 数据结构、`TOOL_REGISTRY`、`execute_tool` 同步分派 | 进程内 |
| `min_agent.py` | ReAct Agent | Thought → Action → Observation 循环 | 进程内 |

## 三、实战一：把 SQLite 订单表包成 MCP Server

Server 侧最核心的写法是装饰器注册工具。订单表字段：`order_id / customer / product / amount / status / created_at`。

```python
# mcp_order_server.py
from mcp.server import MCPServer

server = MCPServer("order-db")

@server.tool()
def get_order(order_id: str) -> str:
    """按订单号查询一单，返回该订单的客户、商品、金额、状态和下单时间。"""
    conn = _connect()
    try:
        row = conn.execute(
            "SELECT order_id, customer, product, amount, status, created_at"
            " FROM orders WHERE order_id = ?",
            (order_id.strip(),),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return f"未找到单号 {order_id} 的订单。"
    return "订单详情：\n" + _format_row(row)
```

几个关键点：

- **参数化查询**：SQL 一律用 `?` 占位符传参，不拼字符串，防 SQL 注入；
- **只返回文本**：工具结果是给模型读的字符串，结构化细节在 Server 内部消化；
- **查不到不报错**：返回「未找到」文本，由 Agent 据此判断，而不是抛异常打断循环；
- **幂等种子**：表为空才写入 6 条示例订单，重复启动不会重复插数据。

Server 支持三种启动方式：`test`（自测）、`stdio`（标准输入输出）、`http`（streamable-http，`127.0.0.1:8768/mcp`）。

## 四、实战二：Client 发现工具并调用

Client 不关心 Server 内部是数据库还是接口，只走协议两步：先发现，再调用。

```python
# mcp_client.py
from mcp import Client

async def discover_tools(client: Client):
    tools = await client.list_tools()
    return list(tools.tools)

async def call_tool(client: Client, name: str, arguments: dict) -> str:
    result = await client.call_tool(name, arguments)
    text = "\n".join(getattr(c, "text", str(c)) for c in result.content)
    if result.is_error:
        raise RuntimeError(f"工具 {name} 调用报错: {text}")
    return text
```

连接方式两种：

- **内存直连**：`Client(mcp_order_server.server)`，测试夹具，不起端口、不走网络；
- **HTTP**：`Client("http://127.0.0.1:8768/mcp")`，连一个已启动的 streamable-http Server。

实测：`list_tools` 拿到 `get_order`、`list_orders` 两个工具及其参数 schema；`get_order("SO-20261101")` 返回张伟的机械键盘 K87、¥329.00、已完成；`list_orders(status="已完成")` 返回 2 条已完成订单。

## 五、实战三：把 MCP 工具接进 ReAct Agent

Agent 主体不直接认识 MCP，它只认自己工具注册表里的 `Tool`。中间加一层**桥接**：把 MCP 工具适配成既有 `Tool` 注册进去，对 Agent 透明。

```python
# mcp_db_tool.py
def _wrap_mcp_call(name: str):
    """生成一个同步 Tool func：内部走 MCP Client 调用。"""
    def _runner(arguments: dict) -> str:
        try:
            return _run_async(_call_order_tool(name, arguments or {}))
        except Exception as exc:
            return f"工具 {name} 调用出错: {exc}"
    return _runner

def register_mcp_order_tools(registry=TOOL_REGISTRY):
    for spec in _TOOL_SPECS:
        registry[spec["name"]] = Tool(
            name=spec["name"],
            description=...,
            parameters=spec["parameters"],
            func=_wrap_mcp_call(spec["name"]),
        )
```

### 同步签名包裹异步 MCP

既有工具链是同步的（`Tool.func(arguments) -> str`、ReAct 循环同步跑），而 MCP Client 的 `call_tool` 是协程。桥接层用 `_run_async` 把单次协程跑成同步结果：

- 当前线程没有 running loop：直接 `asyncio.run(coro)`；
- 已有 running loop：放到独立线程开新 loop 执行，避免嵌套 `asyncio.run` 报错；Client 在该线程内建连，不跨 loop 复用。

### 两个注册细节

- **注册时机**：必须在创建 `ReActAgent` 之前调用 `register_mcp_order_tools()`。Agent 系统提示词里的工具清单来自注册表快照，后补注册不会更新已建好的 Agent；
- **描述兜底**：注册时先 `list_tools` 动态拉取 Server 工具描述（来自函数 docstring），发现失败回退内置描述；进系统目录只取 docstring 首行，避免把 `Args:` 段落一起塞进去。

## 六、一次完整调用链路

```
用户提问：帮我查一下 SO-20261101 这单的情况
  └─ ReActAgent 循环
       ├─ Thought: 用户要查具体一单，调用 get_order
       ├─ Action: get_order
       │    Action Input: {"order_id": "SO-20261101"}
       └─ tools.execute_tool("get_order", ...)
            └─ mcp_db_tool 桥接 Tool.func（同步）
                 └─ _run_async → MCP Client.call_tool（异步）
                      └─ mcp_order_server 查 SQLite
                           └─ 结果文本回填为 Observation
       ├─ Observation: SO-20261101 | 张伟 | 机械键盘 K87 | ¥329.00 | 已完成 | ...
       └─ Final Answer: SO-20261101 是张伟的机械键盘 K87，¥329.00，状态已完成。
```

离线自测（假 LLM 驱动两轮）轨迹如上：第一轮选 `get_order` 并拿到 MCP 观察，第二轮据此给最终回答。既有 `calculator` 工具未被污染，仍能正常分派；不存在单号返回「未找到」，不崩。

## 七、踩过的坑

| 现象 | 原因 | 处理 |
|------|------|------|
| 同步函数里 `await` 不成立 / 嵌套 `asyncio.run` 报错 | 既有工具同步、MCP 调用异步 | `_run_async` 区分无 loop 直接跑 / 有 loop 独立线程开新 loop |
| 建完 Agent 再注册工具，提示词里没有新工具 | 工具清单是注册表快照 | 先注册，再实例化 Agent |
| stdio 模式下连接乱码 / 中断 | 服务端调试日志写进了 stdout，污染 JSON-RPC 流 | 调试日志只写 stderr；stdout 留给协议 |
| 工具描述冗长 | docstring 带 `Args:` 段落整段进提示词 | 进系统目录只取首行功能描述 |
| SQL 拼接风险 | 字符串拼 where 条件 | 全部 `?` 占位符参数化查询 |

## 八、当前边界（如实说明）

- **端到端真实 LLM 未跑**：本周工具链路用离线假 LLM 验证；本地 `.env` 密钥齐备后，可换默认 `chat_completion` 跑一次真实查库对话。
- **知识库 PDF resource 为空 blob**：`data/knowledge/agent-guide.pdf` 暂缺，文件缺失时返回空 bytes 兜底；venv 未装 PDF 库。
- **Inspector 交互截图遗留**：MCP Inspector 调试工具因本机 npm registry 下载限速未能安装启动；链路目前以 Client 控制台文本日志存档，交互截图待网络恢复后补齐。

## 附：项目里的相关文件

- `mcp_order_server.py`：订单库 MCP Server（被连接的一方，查 SQLite）
- `mcp_client.py`：通用 MCP 发现 / 调用封装
- `mcp_db_tool.py`：订单 MCP 工具桥接进 Agent 注册表
- `mcp_hello_server.py`、`mcp_knowledge_server.py`：入门 Server 与知识库 Resource/Prompt
- `tools.py`：工具注册表与同步分派；`min_agent.py`：ReAct 循环

---

*草稿备注（发布前删）：配图可放 ① Agent→Client→Server→DB 链路图 ② 终端运行轨迹截图 ③ 模块目录树；标签建议：Python、MCP、AI Agent、ReAct、SQLite、工具调用。*
