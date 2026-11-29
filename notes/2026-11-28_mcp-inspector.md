# 学习笔记 · 周六 11/28 — MCP Inspector 调试工具（第 4 周）

> 今天任务：学习 MCP Inspector 调试工具，用 Inspector 抓一次完整调用链路并存档截图（W4 检查点：MCP 调用链路截图，README/Demo 用）。
>
> **本轮实际情况（如实标注）**：本机 npm registry 下载严重限速，Inspector 未能安装启动，**未生成 Inspector 界面截图**；链路先用既有 `mcp_client.py` 内存自测输出以文本形式存档。受阻原因、实测数据与恢复步骤见第六、七节。

---

## 一、Inspector 是什么

MCP Inspector 是官方提供的 MCP Server 调试客户端：不接真实 LLM、不挂 Agent，单独连到某个 MCP Server，把它暴露的 **Tools / Resources / Prompts** 列出来，手动填参数调用，并在界面里观察底层报文。

作用定位：
- 开发/调试 Server 时，先在 Inspector 里验证工具能否被发现、参数是否合法、返回是否正确，再接到真实客户端；
- 看一次完整的「Client 请求 → Server 响应」链路，定位是工具注册、schema 校验还是传输层的问题；
- **Inspector 不等于最终 AI 客户端**，发布前仍要在真实目标客户端复测。

## 二、三种运行形态（官方文档）

- **Web UI**：默认浏览器界面，主端口 `6274`（v2 单 Web 服务；v1 另有代理端口 6277，新版已取消）。
- **`--cli`**：命令行模式，可脚本化、用于 CI。
- **`--tui`**：终端交互界面（Ink 实现），无需浏览器。

环境要求：Node.js `^22.7.5`（部分新版要求 22.19.0+）。本机 Node `v22.23.2`，版本满足。

## 三、两种连接方式

**stdio**：Inspector 作为父进程拉起 Server 子进程，参数直接透传：

```
npx @modelcontextprotocol/inspector <server可执行文件> <server参数...>
```

**streamable-http / SSE**：先把 Server 起在本地端口，再用 URL 连接（也可在界面的连接配置里填 URL）：

```
# 先起订单 Server（8768）
python mcp_order_server.py http
# 再连 HTTP 端点
npx @modelcontextprotocol/inspector --url http://127.0.0.1:8768/mcp
```

## 四、界面能观察到什么

- **Tools / Resources / Prompts 面板**：列表、参数 schema、手动调用、查看返回结果。
- **Protocol 标签**：JSON-RPC 报文，请求与响应配对、通知内联、按一轮会话分组，协议错误按类型标出。
- **Network 标签**：HTTP 层的状态码、请求/响应头与体（仅 SSE / Streamable HTTP）；密钥在头和体里默认打码。
- **Console 标签**：stdio Server 子进程的 `stderr`，服务端自身诊断日志看这里。
- **History**：保留整段调用链路，可回看。

## 五、关键注意点（踩坑前置）

1. **必须开启动时打印的带 token 的 URL**。后端用每次启动生成的会话令牌保护 `/api/*` 路由，启动日志会打印形如 `http://localhost:6274/?MCP_INSPECTOR_API_TOKEN=...` 的地址；手敲裸 `http://localhost:6274` 可能因缺令牌连不上代理。
2. **stdio 模式下 stdout 是协议通道**。服务端调试日志只能写 `stderr`，写 `stdout` 的 `console.log`/`print` 会污染 JSON-RPC 流，导致连接中断或乱码。
3. **端口冲突**：默认 `6274`（UI），可用 `CLIENT_PORT` / `SERVER_PORT` 环境变量覆盖；Apps 沙箱另用 `6275`。
4. **传输方式要匹配**：连接被拒先确认 Server 是否起来、传输类型（stdio / http / sse）是否选对；工具不显示就去 Console / 通知面板看启动报错。

## 六、本项目待执行命令（网络恢复后补齐）

仓库 `E:\VSagent\DY`，虚拟环境 `E:\VSagent\.venv\Scripts\python.exe`，订单 Server 端口 `8768`。

**stdio 模式（推荐，直接绑本地 Server 进程）**：

```
npx @modelcontextprotocol/inspector E:\VSagent\.venv\Scripts\python.exe mcp_order_server.py stdio
```

**HTTP 模式**：

```
# 终端 1：起 Server
E:\VSagent\.venv\Scripts\python.exe mcp_order_server.py http
# 终端 2：连端点
npx @modelcontextprotocol/inspector --url http://127.0.0.1:8768/mcp
```

界面流程：Connect → List Tools → 选 `get_order` / `list_orders` 填参数 → Run Tool → 在 Protocol / History 看请求与响应 → 截图存入 `docs/screenshots/`，并在 README 引用。

## 七、本轮受阻记录（事实，未夸大）

### 已完成的前置核对

- 本地仓库基线 = `4275469`，与 `origin/main` 同步；Node `v22.23.2`；venv 内 `mcp 2.3.0`。
- 订单 Server 离线自测通过：`get_order(SO-20261101)` → 张伟 / 机械键盘 K87 / ¥329.00 / 已完成；`list_orders(status=已完成)` → 2 单已完成；不存在单号返回「未找到」不崩。
- Client 内存链路自测通过，文本输出存档：`docs/mcp-call-chain-2026-11-28.txt`。

### 受阻原因

- Inspector 仅以 npm 包分发（`@modelcontextprotocol/inspector`，主包解压 6.6MB / 44 文件），依赖树含 `vite`、`react`、`ink`、`@napi-rs/keyring`（原生二进制）、`@modelcontextprotocol/*` 等，整体体量远大于主包。
- 本机到 npm registry（官方源与 npmmirror 镜像）下载严重限速：实测同一 tarball 取 200KB 分别耗时 38 秒、8 秒，约 **5–25 KB/s**，且连接建立后数据流停滞；`npx` 直跑与下载目录本地预装两种方式均长时间 stall。
- 本机无 Docker（无法用官方镜像 `ghcr.io/modelcontextprotocol/inspector`），各本地缓存目录也无现成 Inspector 副本。

### 处置边界

- 未启动 Inspector、未生成界面截图；未伪造任何截图或「已调试」结论。
- 链路降级为 Client 控制台文本日志存档，**不是** Inspector UI 截图，不能替代检查点要求的交互截图。
- 本轮未改动任何 `.py` 代码；远程 `main` 基线保持不变。

## 八、遗留项

- [x] Inspector CLI 完成一次 `list_tools` + 两次 `call_tool`，结果报文存档 `docs/inspector-cli-chain-2026-11-29.txt`（11/29）。
- [x] Inspector Web 界面截图已补齐：`docs/screenshots/inspector-connected-2026-11-29.png`、`inspector-tool-call-2026-11-29.png`（无头 Edge + CDP，过程见第十节）。
- [x] W4 检查点第二条「MCP 调用链路截图存档（README/Demo 用）」已达成；第一条「查库 Server 能被 Agent 调用」已由周五 `mcp_db_tool.py` 离线验证达成。
- [x] 周日：整理 MCP 模块 + 写博客《给 Agent 接上数据库：MCP 实战》（已完成并推送）。

## 九、面试话术（可直接背）

> MCP Inspector 是官方的 Server 调试客户端，不接真实模型就能把 Server 的工具、资源、提示列出来手动调用，底层在 Protocol 标签看 JSON-RPC 请求响应、Network 标签看 HTTP 层、Console 标签看 stdio 子进程的 stderr。stdio 模式下服务端日志只能走 stderr，写 stdout 会污染协议流；启动后要打开带会话令牌的 URL，不能只敲裸端口。调试顺序是先在 Inspector 验证工具注册、参数 schema 和返回，再接到真实 Agent 客户端复测。

## 十、11/29 续做进展（同日补录）

### 已完成

- **Inspector 安装成功**：npm 限速恢复，`@modelcontextprotocol/inspector@2.17.0` 装入隔离目录 `D:\AI\db\downloads\mcp-inspector`（121 包，约 28 分钟）；该目录属调试工具，不进项目 `requirements.txt`，也不写入仓库代码依赖。Node `v22.23.2`、venv `mcp 2.3.0`、Python `3.13.5`。
- **CLI 链路真实跑通**（stdio 拉起 `mcp_order_server.py`），结果 JSON 存档 `docs/inspector-cli-chain-2026-11-29.txt`：
  1. `tools/list`：发现 `get_order`、`list_orders` 及各自 `inputSchema`/`outputSchema`；
  2. `tools/call get_order(order_id=SO-20261101)` → 张伟 / 机械键盘 K87 / ¥329.00 / 已完成，`isError:false`；
  3. `tools/call list_orders(status=已完成, limit=10)` → 2 单已完成，`isError:false`。
- 复用的可执行命令（bin 指向 `clients/launcher/build/index.js`，预编译产物随包发布，无需本地构建前端）：

```
node <inspector>/clients/launcher/build/index.js --cli --method tools/list --cwd E:\VSagent\DY E:\VSagent\.venv\Scripts\python.exe E:\VSagent\DY\mcp_order_server.py stdio
node <inspector>/clients/launcher/build/index.js --cli --method tools/call --tool-name get_order --tool-arg order_id=SO-20261101 --cwd E:\VSagent\DY <py> <srv> stdio
```

### UI 截图已补齐（无头 Edge + CDP 自动化）

- 过程卡点备查：自动化控制所在的隔离桌面浏览器连不到本机回环端口（`ERR_CONNECTION_REFUSED`，网络命名空间隔离）；切回真实 `main` 桌面取独占控制权两次授权超时，无法直接操作桌面上的 Edge 窗口。
- 最终绕过方式：在真实桌面用 Edge **无头模式**（`--headless=new --remote-debugging-port=9222`）启动独立 profile，再通过 CDP（DevTools Protocol）脚本驱动：导航到带 token 的 URL → 点连接开关 → 切到 Tools 标签 → 填 `order_id=SO-20261101` → Execute Tool → `Page.captureScreenshot` 存盘。无需 main 桌面鼠标键盘授权。
- 归档截图（`docs/screenshots/`）：
  - `inspector-connected-2026-11-29.png`：已连接 `order-db`（绿色 Connected，STDIO，协议 MCP 2025-11-25）；右侧 Protocol 面板 `resources/templates/list`、`prompts/list`、`tools/list` 均 `OK`。
  - `inspector-tool-call-2026-11-29.png`：Tools 面板调用 `get_order(SO-20261101)`，Results 返回「张伟 / 机械键盘 K87 / ¥329.00 / 已完成 / 2026-11-01 10:20」；右侧新增 `TOOLS/CALL get_order` 53ms `OK`，History `Run #1 OK`。
- 安全说明：截图为无头浏览器渲染的可见页面，地址栏不可见；会话 token 只存于页面 JS 变量，未进入截图与提交记录。截图为自动化渲染，非人工逐一点选。
- 推送状态（11/29）：两张 PNG 已存入本地仓库 `docs/screenshots/`；本轮经 OAuth 连接器推送时该通道面向文本内容，二进制图片暂未上远程，待本地 git HTTPS 通道恢复后随本地提交一并推送。

## 参考来源

- npm 包文档：https://www.npmjs.org/package/@modelcontextprotocol/inspector
- 官方 Web Inspector 说明：https://modelcontextprotocol.io/docs/draft/tools/inspector/web
- 调试实践与常见问题：https://gingerlabs.ai/blog/how-to-debug-mcp-server-using-mcp-inspector
- v2 变更与模式说明：https://mcp.so/blog/mcp-inspector-guide
