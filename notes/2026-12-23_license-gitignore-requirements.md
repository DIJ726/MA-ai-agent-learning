# 2026-12-23（W8 周三）加 MIT License、.gitignore、requirements、清理 commit

## 0. 今天的计划原文

W8（12/21–01/01）：项目收尾 + GitHub 发布 + 简历冲刺。今天 Windows 桌面仍不在线，原文沿用 12/20 读到的第 129–144 行：

| 日期 | 待办 |
|---|---|
| 周一 12/21 | 整理目录结构：src/ tests/ docs/ docker/；补单元测试 |
| 周二 12/22 | 写中英文 README：项目简介、架构图、技术栈、快速开始、Demo |
| 周三 12/23 | 加 MIT License、.gitignore、requirements、清理 commit ← 本笔记 |
| 周四 12/24 | 写第三篇博客《用 Cursor 从零开发多智能体销售系统》 |
| 周五 12/25 | 简历项目栏撰写（对照 JD 逐条映射） |
| 周六 12/26 | 准备面试话术：为何选 LangGraph？MCP vs 传统 function call？RAG 如何优化召回？ |
| 周日 12/27 | 正式将项目设为 Public、投出实习申请（含旺小宝同类岗位） |

## 1. 今日学习要点

- **MIT License 是最宽松的主流开源协议。** 只要求保留版权声明与许可声明，允许别人自由使用、修改、商用、再发布，且作者不承担担保责任。对「简历作品仓库」来说它解决的是「别人能不能合法看、抄、用」的顾虑：没有 LICENSE 的公开仓库默认保留所有权利，面试官想引用你的代码反而没有明确授权。新增 `LICENSE` 用标准 MIT 全文（不改一个字，GitHub 才能自动识别为 MIT）。
- **版权署名写谁。** 标准格式是 `Copyright (c) 年份 版权人`。今天写的是 GitHub 账号名 `DIJ726`（不擅自用真实姓名），年份 2026；想改真实姓名只需改第一行。License 只覆盖本仓库自有代码，仓库里调用的 DashScope / MCP / LangGraph 等第三方服务与库仍受各自条款约束。
- **`.gitignore` 是仓库的「防误提交」闸门。** 分五类：密钥（`.env`、`.env.*`）、Python 缓存与构建（`__pycache__/`、`*.py[cod]`、`*.egg-info/`、`.pytest_cache/`、`.venv/`、`venv/`、`build/`、`dist/`）、编辑器 / 系统（`.vscode/`、`.idea/`、`.DS_Store`、`Thumbs.db`）、日志（`*.log`）、本地生成物（`data/*.db`、`data/knowledge/*.pdf`、`data/rag_index.json`）。改完要用 `git check-ignore -v <路径>` 验证命中的规则，再用 `git ls-files -i -c --exclude-standard` 确认没有已跟踪文件被新规则误伤。注意 `.pytest_cache/` 之前只是被 pytest 自己生成的内部 `.gitignore` 盖住，仓库根 `.gitignore` 里并没有它。
- **requirements.txt 要对得上代码的真实 import。** 今天把 `src/` `tests/` `scripts/` 的 import 全量统计了一遍：第三方只有 `requests`、`httpx`、`mcp`、`langgraph`、`fastapi`、`uvicorn`、`pydantic`、`pypdf`、`pytest`（`starlette` 用的是 `run_in_threadpool`，随 fastapi 带出；`langchain-core` 随 langgraph 带出）。原文件缺一条直接 import 的 `pydantic`（一直靠 fastapi 间接安装），补上 `pydantic>=2` 显式声明；每行加「实测版本」注释，把「约束看 requirements、事实看实测」两个口径分开写。
- **验证 requirements 是否完整，最硬的办法是全新 venv 只装它再跑测试。** `python -m venv /tmp/reqcheck-venv` → `pip install -r requirements.txt` → `pytest tests -q` + 19 个脚本。因为约束写成下限（`langgraph>=1.2` 等），pip 装到的是 latest（langgraph 1.3.6、mcp 2.4.1、fastapi 0.168.4、uvicorn 0.58.0、pypdf 7.4.2），这顺带验证了「下限区间内升级不会把 72 个用例跑挂」。
- **「清理 commit」先分清能做什么、不能做什么。** 提交历史清理一般指三件事：① 查敏感信息（密钥、`.env`）有没有进过历史；② 查有没有不该入库的大文件 / 二进制；③ 把试错提交 squash 成一条、改提交信息。前两件是审计：用 `git rev-list --all` 逐提交 `git grep` 扫 `sk-`、`DASHSCOPE_API_KEY=`、`ghp_`、AKIA、私钥头等模式；`git log --all -- .env` 查 `.env` 是否被跟踪过；`git rev-list --objects --all | git cat-file --batch-check` 排最大 blob。
- **改写历史为什么要谨慎。** `git commit --amend` / `rebase -i` / `git filter-repo` 都会产生新的提交哈希，与远程分叉，必须 `git push --force`（或 `--force-with-lease`）才能推上去；别人已经克隆的副本、PR、引用都会受影响，多人协作时属于破坏性操作。今天云主机没有 `git push` 凭据、GitHub 连接器只能「追加提交 / 删文件」，不能强推；且改写历史不可逆、需本人授权，所以只做了审计并留结论，没有动历史。

## 2. 今天交付了什么

| 位置 | 变更 |
|---|---|
| `LICENSE`（新增） | MIT License 标准全文，`Copyright (c) 2026 DIJ726` |
| `.gitignore` | 从 9 行扩到 31 行，分五组：密钥 / Python 缓存与构建 / 编辑器与系统 / 日志 / 本地生成物；新增 `.env.*`、`*.py[cod]`、`*.egg-info/`、`.pytest_cache/`、`.venv/`、`venv/`、`build/`、`dist/`、`.vscode/`、`.idea/`、`.DS_Store`、`Thumbs.db`、`*.log`、`data/rag_index.json` |
| `requirements.txt` | 8 项 → 9 项（补 `pydantic>=2`）；分组注释 + 每行实测版本 + 实测环境说明 |
| `README.md` | 阶段进度 W8 行补 `README.md`/`README_EN.md`/`LICENSE`；目录结构树加 `.gitignore`、`LICENSE`；W8 进度加 12/23 条目；已知边界加「License 署名与历史」；文末新增「许可证」小节 |
| `README_EN.md` | Repository layout 加 `LICENSE`；Progress 的 W8 行与说明补 12/23 条目；文末新增 `## License` |
| `notes/2026-12-23_license-gitignore-requirements.md`（新增） | 本笔记 |

本日未改任何代码与测试。**推送方式**：云主机仍无 `git push` 凭据，用 GitHub OAuth 连接器的 `push_files` 整文件推送，推完 `git fetch` 并逐文件 `diff` 校验与本地一致。

## 3. 提交历史审计（「清理 commit」的审计结果与结论）

### 3.1 扫描结果

| 检查项 | 方法 | 结果 |
|---|---|---|
| 真实密钥进过历史？ | 全 100 个提交逐提交 `git grep -E` 扫 `sk-[A-Za-z0-9]{16,}`、`DASHSCOPE_API_KEY=[^ <]`、`QWEATHER_API_KEY=[^ <]`、`ghp_…`、`github_pat_`、`AKIA…`、`BEGIN … PRIVATE KEY` | 无真实密钥。只命中 5 处占位写法：`README.md` / `README_EN.md` 的 `DASHSCOPE_API_KEY=...`、`blog/2026-11-15_first-llm-script.md` 的 `sk-你的key`、`Dyqwen.py`（迁移前旧路径）与 `src/Dyqwen.py` 的注释 `DASHSCOPE_API_KEY=sk-...` |
| `.env` 被跟踪过？ | `git log --all --name-only -- .env`，并筛历史中出现过的 `.env` / `.env.*` 文件名 | 没有；`.env` 一直在 `.gitignore` 里（本地 56 字节未跟踪/已忽略） |
| 大文件 / 二进制？ | `git rev-list --objects --all` 排 blob 大小；列历史文件名后缀 | 最大 blob 53KB（`rag_retriever.py`），前 15 全是 `.py` / `.md` 源码；无非预期后缀文件 |
| 历史里的 `.github/` 残留？ | `git log --all --oneline -- .github`、当前树 `git ls-tree` | 历史上有 4 条相关提交（探针 + 临时迁移 workflow），当前树里没有 `.github/` 目录 |
| 作者分布 | `git log --format='%an <%ae>'` | 98 条本人（滴尽）+ 2 条 `github-actions[bot]`（迁移提交） |

### 3.2 噪音提交（只影响观感，不影响内容）

- **12/12 GraphRAG 试错链**：`d8651d6`（1 行）→ `5d58539`（主体 631 行）→ `cb8a80f`（自测汇总行补 1 个 `+`）→ `2c7f045`（同类再补 1 个 `+`）。连同当天的 `fa0c2ec`（笔记 125 行）是 5 条；其中 3 条本可并进 `5d58539`。
- **12/21 Actions 探针 / 临时迁移**：`c3be8e7`（探针 workflow）、`a7f33ae`（bot 写探针文件）、`8690279`（临时迁移 workflow，最终被 `6e1cda3` 删除）、`3160346`（服务端 `git mv` 26 个 `.py`）。`3160346` 是真实迁移提交、含 26 条 rename 记录，不能删；`c3be8e7` / `a7f33ae` / `8690279` 是过程文件（当时用完已 `delete_file`）。

### 3.3 结论：不改写历史

1. **能力**：连接器只有 `push_files` / `delete_file`，只能在 HEAD 上追加提交，没有改 ref / 强推接口；云主机无凭据。
2. **风险**：改写历史要强推、不可逆，属「覆盖不可恢复内容」，用户规则要求先获批；且改动会让本地 Windows 旧克隆（停在 `52246cb`）与远程彻底分叉，重新 clone 成本更高。
3. **收益低**：审计未发现任何需要「抹掉」的内容（无密钥、无大文件），噪音提交只是过程痕迹，对 `git clone`、面试官阅读 README 没有实质影响。
4. 如本人以后想 squash，需在 Windows 本地 `E:\VSagent\DY` 先 `git pull`，在有凭据的环境执行 `git rebase -i <base>` 或 `git filter-repo` 并 `git push --force-with-lease`；本次未做，也未生成脚本。

## 4. 验证（云主机）

- **全新 venv 验证 requirements.txt**：`/home/user/.venv-langgraph/bin/python -m venv /tmp/reqcheck-venv` → `pip install -r requirements.txt`（32s，rc=0，装到 requests 2.34.2 / httpx 0.29.0 / mcp 2.4.1 / langgraph 1.3.6 / fastapi 0.168.4 / uvicorn 0.58.0 / pydantic 2.14.4 / pypdf 7.4.2 / pytest 9.2.0）→ `pytest tests -q` → **72 passed in 1.86s**；19 个脚本自测 + `graphrag_min_demo.py --compare` 全部 exit 0。改后的 requirements（加 `pydantic>=2` 与注释）在已装环境重新 `pip install -r` rc=0。
- **开发环境回归**（`/home/user/.venv-langgraph/bin/python`）：`pytest tests -q` → **72 passed**；19 个脚本 + compare 全部 exit 0。
- **`.gitignore` 规则生效**：`git check-ignore -v` 对 `.pytest_cache/`、`.venv/`、`build/`、`dist/`、`*.log`、`.idea/`、`.vscode/`、`.DS_Store`、`Thumbs.db`、`data/rag_index.json`、`.env`、`.env.local`、`.env.bak2`、`data/*.db`、`data/knowledge/*.pdf`、`__pycache__/` 全部命中对应行；`git ls-files -i -c --exclude-standard` 为空（无已跟踪文件被误伤）。
- **LICENSE**：标准 MIT 全文（21 行），首行 `MIT License`、第 3 行 `Copyright (c) 2026 DIJ726`，无额外改动（GitHub 许可证识别按标准全文匹配）。
- **远端一致性**：`push_files` 后 `git fetch origin`，`git show origin/main:<path>` 与本地 `LICENSE`、`.gitignore`、`requirements.txt`、`README.md`、`README_EN.md`、`notes/2026-12-23_license-gitignore-requirements.md` 逐字节 `diff` 一致；`git reset --hard origin/main` 后工作区干净。

## 5. 没验证 / 没做的（如实）

- **GitHub 是否把 LICENSE 识别为 MIT**：未查（匿名 REST API 有 60 次/小时限流，未调用仓库 license 接口）；只核对了文件内容是标准 MIT 全文。
- **历史未改写**：12/12 的试错提交与 12/21 的探针 / 临时 workflow 提交仍保留在历史里（理由见 3.3）；squash 需要本人在有凭据的 Windows 本地决定是否执行。
- **未新增 `.env.example`**：原文只要求「加 MIT License、.gitignore、requirements、清理 commit」，没有额外造文件；`.env` 需要的变量已在 README 快速开始与 `docker/docker-compose.yml` 注释里写明（`DASHSCOPE_API_KEY`，可选 `API_ACCESS_KEY`）。
- **README 里 12/21 的旧描述未回改**：中文 12/21 进度里的「约 3s」为当时实测，今天未改。
- **版权人未用真实姓名**：`DIJ726` 是假设（账号名），如需真实姓名只改 `LICENSE` 第一行。

## 6. 留给后面

- 周四 12/24：第三篇博客《用 Cursor 从零开发多智能体销售系统》（`blog/` 现有 3 篇草稿，均未发布平台）。
- 周五 12/25：简历项目栏（对照 JD 逐条映射）。
- 周六 12/26：面试话术三题（为何选 LangGraph / MCP vs 传统 function call / RAG 如何优化召回）。
- 周日 12/27：检查点对照——Public（匿名 API 显示当前已是 public）、README/Demo/架构图/License 齐全（今天补齐 License）、3 篇博客链接挂进 README（第 3 篇周四写）、简历每条要求有证明。
- 待用户拍板：是否在有凭据的本地 squash 噪音提交；是否补录 Demo GIF / 装 Docker 实测 compose。
