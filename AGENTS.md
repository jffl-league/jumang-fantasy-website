# 工程与 Agent 协作规范

本仓库托管 JFFL 静态站（`preview-fusion/`）及其 ESPN / NFLverse 数据同步链路。所有协作者与编码 Agent（含 WorkBuddy / CodeBuddy / Antigravity 等）在本仓库开发时均须严格遵守以下规范：

## 1. 目录分层与模块归属（严禁在根目录堆代码）
修改或新增代码时，必须按以下职责落到对应目录，**不得**把业务逻辑或业务配置堆到根目录：

- `config/league.json`：集中业务配置（默认联盟 ID、赛季/周次、赛制参数、归档保留数、6 检查点时间表、EdgeOne 部署配置）。
- `src/cli.py` 与 `src/sync.py`：统一 CLI 入口（`python -m src.cli <command>`）及全流程串联编排器。
- `src/common/`：共享基础设施（`constants.py` 映射常量、`config.py` 配置与 `.env` 加载、`io.py` 二进制原子写盘与备份、`protocol.py` `SYNC_RESULT` / `RELEASE_RESULT` 输出与脱敏、`summary.py` Step Summary 诊断渲染、`logging.py` 结构化 JSONL 日志/漂移统计/状态快照）。
- `src/espn/`：ESPN 抓取、检查点窗口状态机、Cookie 凭据体检与 `espn_raw/` 归档。
- `src/league/`：`league.json` 构建、阵容解析、比分/分块实证对账、diff 报告、红黑榜重算与放行体检 CLI。
- `src/models/`：季后赛概率、分区锁定与种子枚举模型（`odds.py`）。
- `src/pbp/`：NFLverse parquet 缓存下载、基线重建、PBP 快照刷新编排与确定性导出器（`pbp_export.py`）。
- `src/server/`：HTTP API / SPA 服务路由（`app.py`、`helpers.py`、`routes_*.py`）与自动同步调度器（`scheduler*.py`）。
- `src/db/`：SQLite 状态存储、Schema 迁移与工作区数据导入（`store.py` 等）。
- `src/atlas/`：球员图鉴 DuckDB 聚合、评分守卫、数据加载与分片构建。
- `src/players/`：球员注册表、基础名单发布、核心名单策略与选秀数据供给。
- `src/deploy/`：腾讯云 EdgeOne Makers 一键部署（`edgeone.py`）、静态站白名单 zip 打包（`pack.py`）与凭据防泄露校验。
- `preview-fusion/`：静态站前端代码（`*.js` / `*.css` / `index.html`）、长图渲染（`build-long.cjs` / `longreport.cjs`）及生成的站点数据 `preview-fusion/data/`。
- `tests/`：离线单元测试与前端回归测试（Python `unittest` + Node `tests/frontend/*.test.mjs`）。
- **统一 CLI 与零散脚本归零**：所有 Python 执行入口已统一收口至 `python -m src.cli <command>`，**严禁**在仓库根目录新增零散 `.py` 业务或转发脚本；所有实现改动必须落在 `src/` 与 `config/`。

## 2. 模块化设计与公共层规范
- **公共/共享层准入门槛与规模（`src/common/`、`preview-fusion/shared/`）**：仅收口 genuinely 通用且至少被 **2–3 处独立调用方** 复用的基础设施与工具；单模块或单流程辅助函数留在归属业务目录内，避免倾倒进共享目录。共享纯工具/算法模块按主题内聚（拒绝无主题的 `misc.py` 杂物桶，也不为凑行数强拆碎片），**软上限放宽至 ~1,000–1,500 行**。
- **业务逻辑与编排层拆分重点（`src/server/`、`src/players/`、`src/pbp/`、`src/atlas/`、`preview-fusion/atlas/` 等）**：有状态、多分支或 UI 控制器/编排类模块按职责阶段拆分，**目标 ~300–700 行/模块**；禁止为凑行数编写无意义的薄转发壳文件。
- **声明式与单文件分发资产豁免**：样式表（`.css`）、配置/规则 JSON、静态查找表/字段目录、Tampermonkey 单文件分发脚本（`preview-fusion/userscripts/jffl-scoring.user.js`）及声明式模板不受代码行数限制，按清晰分区注释组织。
- **计算与 IO 解耦**：纯计算、状态判定、数据清洗逻辑必须独立成纯函数，与网络请求、文件读写、CLI 参数解析分离，确保可在无外网、无真实 Cookie 的条件下独立单测。
- **禁止复制粘贴**：常量映射、配置读取、原子写盘、协议输出一律复用 `src/common/`，不得在多个模块中重复定义。

## 3. 跨平台优先（严禁平台与本机路径硬编码）
- **严禁在源码或脚本中硬编码个人或操作系统专属绝对路径**（例如 Windows 盘符 `C:\` / `D:\`、个人工作目录或固定的浏览器安装路径）。
- 项目内路径必须基于 `REPO_ROOT`、`__file__` 或 `__dirname` 相对解析，并支持通过命令行参数（`--root`、`--out`）或环境变量（`CHROME_PATH` 等）覆盖。
- 可执行文件探测（如 Chrome / Chromium / Edge、Python）必须同时兼容 Linux、macOS 与 Windows，确保链路无需改代码即可在本机开发、Linux 服务器、容器或 CI 中运行。

## 4. 凭据与安全隔离
- 敏感凭据（`ESPN_SWID`、`ESPN_S2`、`EDGEONE_API_TOKEN`）**只能**从进程环境变量（最高优先级）或仓库根目录被 `.gitignore` 排除的 `.env` 文件读取。
- **严禁**打印、记录日志、落盘写入 `preview-fusion/` 数据/JS/HTML/PNG/部署包，或将真实凭据与 `.env` 提交至 Git。

## 5. 语言规范、静态检查与显式依赖
- **Python**：遵循 [pyproject.toml](pyproject.toml) 中的 `ruff`（代码检查与格式化）及 `pyright` / Pylance 静态类型检查；运行时依赖统一声明在根目录 `requirements.txt`，开发检查工具（`ruff`、`pyright`）声明在 `pyproject.toml` 的 `[project.optional-dependencies].dev`。
- **JavaScript / CommonJS**：遵循 [eslint.config.mjs](eslint.config.mjs)（ESLint）、[.prettierrc.json](.prettierrc.json)（Prettier）及 [jsconfig.json](jsconfig.json)（TypeScript `checkJs`）类型检查；所有 Node 依赖统一声明在根目录 `package.json` 与 `package-lock.json`。
- **禁止隐式全局依赖**：核心构建与数据脚本不得依赖未在清单中声明的全局 `node_modules` 或系统全局 Python 包。

## 6. 回归测试与提交前强制门禁
- **同步补测**：新增或修改 `src/`、`config/`、`preview-fusion/*.js` / `*.cjs` 逻辑时，必须同步补充或更新 `tests/` 下对应的离线单元测试（零联网、零真实 Cookie、使用临时目录隔离）。
- **契约与守卫不可破坏**：保持 `python -m src.cli <command>` 各子命令的 CLI 参数、退出码、`SYNC_RESULT` / `RELEASE_RESULT` JSON 输出结构，以及所有数据质量守卫（`reconcile.py` 对账校验、`build-long.cjs` `jumpEvents` 守卫、`pack.py` 凭据扫描）完整。
- **提交前必须全项跑通**（可直接执行 `npm run check:all`）：
  - Python：`.venv/bin/ruff check .`、`.venv/bin/ruff format --check .`、`.venv/bin/pyright`
  - JS：`npm run lint:js`（ESLint）、`npm run format:js:check`（Prettier）、`npm run typecheck:js`（`tsc -p jsconfig.json --noEmit`）
  - 离线单测：`npm run test:py`（`unittest`）、`npm run test:js`（`node --test`）
  - 链路门禁：`.venv/bin/python -m src.cli check --self-test`、`node preview-fusion/build-long.cjs --root=. --dry-run`

## 7. 分支协作规范（`dev` / `prod`）
- **日常开发一律在 `dev` 分支进行**：重构、新功能开发与本地校验均提交到 `dev`，严禁直接向 `prod` 提交未验证改动。
- **安全发版与一键回滚**：经 `npm run check:all` 验证通过后，通过 `dev → prod` Pull Request（Merge Commit）合入生产；若合入后运行异常，直接在 GitHub 对应 PR 点击 **Revert**（或 `git revert -m 1 HEAD`）立即退回上一稳定版本。

## 8. 文档与多 Agent 规范边界
- **`AGENTS.md`（AI 共同规范主源）**：本文件是仓库唯一权威的跨工具 AI 工程规范。各工具专属入口（`CODEBUDDY.md`、`.codebuddy/rules/`、按需补充的 `CLAUDE.md` 等，以及本地私有规则）仅保留工具差异配置与极短核心红线，统一引流至 `AGENTS.md`，**严禁**全文复制导致多份漂移。
- **`COLLABORATION.md`（人类协作与操作指南）**：统一承接面向协作者的实操手册与 SOP（分支操作、各 AI 工具正确打开仓库根目录与新会话验真步骤、PR 描述写法、凭据隔离与发版回滚流程等）。
- **`README.md`（仓库现状与待办总览）**：仅维护现行目录架构、核心能力、运行/运维方式与未完成待办；架构或使用方式有实质变化时，原地更新对应章节，而非在文末堆叠新章节；**不得**追加单次 PR / 发版 / 任务书的「本次改动」、改动文件清单、审核重点、测试摘要或「未提交/未部署」声明。
- **过程明细归位 Git / PR**：上述逐次变更记录与验收结果一律写在 Git Commit Message 或 GitHub Pull Request Description 中。
