# 2026-12-27（周日 · W8 第 7 天）：投递包 + W8 检查点最终核对

## 0. 今日待办（计划原文）

> 计划原文在 Windows 桌面 `C:\Users\Ma\Desktop\机器人\制定八周学习计划_2026-11-07_20-15.md`。今天可用环境列表里只有云主机，**Windows 桌面不在线，未能重读原文件**；下列原文按 12/26 直接读取的 W8 段落（第 129–146 行）记录，当天已核对。

| 日期 | 待办 |
|---|---|
| 周日 12/27 | 正式将项目设为 Public、投出实习申请（含旺小宝同类岗位） |

**W8 检查点（1/1 前必须达成）**

- [ ] GitHub 项目 Public 发布，README/Demo/架构图/License 齐全
- [ ] 3 篇技术博客链接挂进 README
- [ ] 简历完成，每条招聘要求都有对应证明

## 1. 今天实际完成与未完成

| 事项 | 状态 | 说明 |
|---|---|---|
| 核实项目 Public 状态 | ✅ 已核实 | 仓库当前就是 public，无需改设置（证据见第 2 节） |
| 核实 README / 架构图 / License / 博客链接 | ✅ 已核实 | 均在远程 `main`；License 被 GitHub 识别为 MIT |
| 准备投递材料 | ✅ 已写入 `resume/application-kit.md` | 硬门槛自查 + 候选岗位池 + 打招呼 / 邮件模板 + 记录表 |
| **实际投出实习申请** | ❌ **未投出** | 需要本人招聘平台账号、真实姓名 / 手机 / 邮箱 / 教育经历和一份真实目标 JD；助手不能代填代投，也不该虚构「已投递」 |
| W8 检查点最终核对 | ✅ 已完成 | 三项均为 `[~]`（部分达成），没有一项可以按原文口径打 `[x]`，详见第 4 节 |

## 2. 核实证据（2026-12-27）

**GitHub 仓库元数据**（通过 GitHub OAuth 连接器 `search_repositories` 查询 `repo:DIJ726/MA-ai-agent-learning` 返回）：

- `private: false`，`visibility: "public"`，`archived: false`，默认分支 `main`
- `license: {"key": "mit", "name": "MIT License", "spdx_id": "MIT"}`（GitHub 已识别出 MIT License）
- `description: "AI Agent 开发学习项目"`，`language: "Python"`，`pushed_at: "2026-12-26T04:40:17Z"`
- 创建于 `2026-11-04T13:34:07Z`，当前 stars 0 / forks 0（个人学习项目，不追求热度）

**匿名访问复核**（不登录、不带令牌）：

- `https://raw.githubusercontent.com/DIJ726/MA-ai-agent-learning/main/README.md` → HTTP 200，44928 字节，与本地 `README.md` 大小一致
- `https://codeload.github.com/DIJ726/MA-ai-agent-learning/tar.gz/refs/heads/main` → HTTP 200，343914 字节，压缩包含 `LICENSE`、`README.md` 等根目录文件
- GitHub 仓库网页标题为 `GitHub - DIJ726/MA-ai-agent-learning: AI Agent 开发学习项目`，页面出现 `MIT License`
- 说明：直接调 `api.github.com` 匿名接口返回 403（出口 IP 限流），所以公开性证据以 OAuth 连接器查询 + 匿名 raw / codeload / 网页为准

**README 齐全度**（`README.md` 455 行 / `README_EN.md` 318 行，均有中文 / 英文切换）：

- 项目简介 ✅、系统架构图（四层 Mermaid）✅、技术栈表 ✅、快速开始 ✅、Demo ✅（5 段真实输出摘录，含 pytest 72 passed、GraphRAG `--compare`、RAG / RAG+LangGraph 自测、FastAPI 离线自测与 `/health` 实跑）
- 技术博客小节：4 篇草稿相对链接全部挂上 ✅；**4 篇均未发布到掘金 / 知乎等平台**
- W5 / W6 / W7 / W8 检查点与进度小节齐全；已知边界与遗留写在第 436 行起

**仓库树**（远程 `main`，今日推送前 118 个提交）：`src/` 26 个 `.py` 共 9455 行、`tests/` 7 个测试文件 72 例、`notes/` 48 篇、`blog/` 4 篇、`docker/`、`docs/`、`resume/`、`interview/`、`scripts/`、`data/`、`LICENSE`、`README.md`、`README_EN.md`、`requirements.txt`、`.gitignore`、`.dockerignore`。

## 3. 投递：为什么没投出 + 旺小宝岗位核对

**没投出的直接原因**：招平台投递要登录本人账号并填写真实个人信息；仓库里只有占位符 `〈姓名〉` 等，也没有目标岗位的真实 JD 原文。助手不掌握这些信息，也不能替你注册 / 操作招聘账号，所以只能把投递前的工作备齐。

**旺小宝当前岗位核对**（2026-12-27 搜索，**只读 BOSS 直聘搜索摘要，未打开原页**）：

- 在招的是「算法实习生」，地点成都，更新于 2026-12-25
- 摘要明确写学历 **硕士**、5 天/周、6 个月；职责含 AI Agent 设计、数据工程（清洗 / 指令增强 / 偏好对齐）、MoE / RLHF / DPO / LoRA、自动化 benchmark
- 对本科在读的你：**学历硬门槛不符**，且一半以上职责偏算法训练，与仓库的 Agent 编排 / MCP / RAG 应用层强项不对口；不建议作为主投

**备好的投递包** `resume/application-kit.md`：

- 旺小宝岗位核对表（链接：https://m.zhipin.com/job_detail/ea885d8b5cfb703f03By3965GVZU.html ）
- 5 个本科可投 / 方向对口的候选岗位（华懋科技东阳研究院、360 集团、衍复投资、海尔、普惠恒丰，另附南京世和基因作参考），逐条列出学历 / 到岗 / 对口点 / 真实缺口 / 链接；全部只读搜索摘要
- BOSS 直聘首条打招呼话术、邮件正文模板（全是 `〈…〉` 占位）
- 投递当天 10 分钟清单 + 投递记录表

## 4. W8 检查点最终核对（2026-12-27）

| # | 原文检查点 | 最终标记 | 已核实证据 | 还差什么 |
|---|---|---|---|---|
| 1 | GitHub 项目 Public 发布，README/Demo/架构图/License 齐全 | `[~]` | 仓库 `visibility=public`（匿名可读 README、可下载源码）；中英文 README、Mermaid 架构图、MIT License（GitHub 识别为 MIT）齐全；README 的 Demo 节有 5 段真实输出摘录 | **没有 Demo 录屏 / GIF**（只有文字输出摘录，需桌面录屏）；无前端页面；`docker compose up` 未实跑；`agent_api` 真实密钥 `/chat` 未端到端验证 |
| 2 | 3 篇技术博客链接挂进 README | `[~]` | README「技术博客」小节已挂 4 篇草稿的相对链接（含计划口径第 2 篇《从 0 搭一个带知识库的客服 Agent》、第 3 篇《用 Cursor 从零开发多智能体销售系统》） | **4 篇均未发布到任何平台**（掘金 / 知乎发布需本人账号）；第 4 篇如实声明本机未装 Cursor、仓库无 CRM 成品 |
| 3 | 简历完成，每条招聘要求都有对应证明 | `[~]` | `resume/README.md`：头部占位 + 项目经历投递版 5 条 + 按证据分级的技能栏；`resume/jd-mapping.md`：19 条要求逐条映射（✅ 8 / 🟡 4 / ❌ 5 / 如实填写 2）；`resume/application-kit.md`：投递包 | **没有真实目标 JD 原文**，第 2 节要求列仍是 6 条公开摘要的归纳；头部姓名 / 联系方式 / 教育经历为占位待本人补；5 条要求无证明（AI 编程工具实操、Docker、向量库、前端、A2A）；**尚未实际投递** |

**最终结论**：W8 三项检查点 **0 项完全达成、3 项部分达成（`[~]`）**。按原文「1/1 前必须达成」的严格口径，**未全部达成**，不追认为 `[x]`。原因不是代码或文档没写，而是三件需要本人 / 外部条件的事没发生：录屏、平台发博客、用真实信息与真实 JD 实投。

**离 1/1 还有 5 天，要补只需要本人做三件事**：

1. 用桌面录屏 1–2 分钟（跑 `pytest tests -q`、`python src/langgraph_customer_service.py` 或 `python src/graphrag_min_demo.py --compare`），存 `docs/` 并在 README Demo 节嵌入（GIF 若太大可只放视频链接）；
2. 把 `blog/` 里 2–3 篇草稿贴到掘金 / 知乎，把平台链接补进 README「技术博客」小节；
3. 用 `resume/application-kit.md` 填真实信息导出 PDF，选 1–2 个本科可投岗位实投，投完把 `resume/jd-mapping.md` 第 2 节按真实 JD 原句重排。

## 5. 今日验证

- 未改任何代码、测试、依赖；只新增 / 修改 `resume/`、`notes/`、`README.md`、`README_EN.md` 文档。
- 最终回归（云主机 `/home/user/.venv-langgraph/bin/python`，2026-12-27）：
  - `python -m pytest tests -q` → **72 passed**（5.38s）
  - 18 个离线自测脚本（observability、agent_api、rag_retriever、langgraph_rag_service、langgraph_customer_service、crew 三件套、tools、memory、min_agent、langgraph_intent_routing、langgraph_min_graph、mcp 三 Server、mcp_client、mcp_db_tool）全部退出码 0
  - `python src/graphrag_min_demo.py --compare` → 退出码 0
- 新增 / 修改文档中无密钥字面量，`.env` 未被跟踪。

## 6. 八周收尾盘点

| 项 | 数字（截至 12/26 远程 `main`；今日文档提交另计） |
|---|---|
| 提交数 | 118 |
| `src/` | 26 个 `.py`，9455 行 |
| `tests/` | 7 文件 72 例 |
| `notes/` | 48 篇（今日新增本篇为第 49 篇） |
| `blog/` | 4 篇草稿（0 篇发布） |
| 其他文档 | 中英文 README、Mermaid 架构图、`docs/`、`resume/`（含 `application-kit.md`）、`interview/interview-qa.md` |
| 工程化 | MIT `LICENSE`、`.gitignore`、`.dockerignore`、`requirements.txt`（9 项带实测版本）、`docker/` 骨架（未实跑） |
| 检查点 | W5 达成；W6 2 项达成、技术博客 `[~]`；W7 0/3 顺延；W8 0/3 完全达成、3 项 `[~]` |

## 7. 没验证 / 没做的

- 没实际投递任何岗位；没打开任何候选岗位原页（只读搜索摘要），岗位是否仍在招未核。
- 没重读 Windows 上的计划原文（桌面今天不在线），按 12/26 已直接读取的 W8 原文段落执行。
- 没有 Demo 录屏 / GIF、没有前端、没有 A2A、`docker compose up` 未实跑、`/chat` 真实密钥路径未端到端验证（历史欠账不变）。
- 未验证 GitHub 仓库 topics 是否设置（连接器搜索结果未返回该字段）；未改仓库任何设置（它本来就是 public）。

## 8. 留给本人 / 后续

- 三件本人动作：录屏 → 发博客 → 用真实信息与真实 JD 实投（见第 4 节）。
- 如拿到目标岗位真实 JD：把 `resume/jd-mapping.md` 第 2 节要求列换成原句重核，再按 JD 从 `interview/interview-qa.md` 里挑题准备。
- 仍未决：`LICENSE` 版权人是否改真实姓名；是否回补官方 `crewai`、Docker 实跑、RAGAS 类评测集；Windows 本地 `E:\VSagent\DY` 是否同步（目前停在旧提交）。
