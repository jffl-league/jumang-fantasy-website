# 巨蟒橄榄球范特西联盟 · 周报站与数据链路

JFFL（巨蟒橄榄球范特西联盟）周报静态站及 ESPN / NFLverse 数据同步链路。本项目为**独立非官方**的范特西竞技社群项目，与 National Football League (NFL)、ESPN 及 nflverse 项目无任何隶属、授权、赞助或背书关系。

---

## 1. 项目结构

```
JFFL-Fantasy-Web/
├── .github/workflows/           GitHub Actions 自动化工作流
│   ├── ci.yml                   PR / 分支门禁 CI（运行 npm run check:all）
│   └── sync-and-deploy.yml      6 检查点云端定时同步、长图渲染与 EdgeOne 自动部署
├── preview-fusion/              静态站（部署根目录）
│   ├── index.html               页面入口（双皮肤：荣耀版 / 经典版）
│   ├── *.js / *.css             前端逻辑与样式
│   ├── assets/                  Logo、队标、手册 PDF、二维码
│   ├── data/                    已生成的联盟数据（站点直接读取）
│   │   ├── league.json          联盟快照：球队、阵容、积分、赛果、预计分
│   │   ├── pbp-snapshot.json    逐档胜率曲线与关键事件
│   │   ├── pbp-manifest.json    快照哈希门禁
│   │   ├── friend-report.json   红黑榜
│   │   ├── bye-weeks.json       轮空周配置
│   │   └── sync-status.json     可选只读同步健康状态快照（由 --write-status 生成）
│   ├── build-long.cjs           周报长图增量构建入口
│   ├── longreport.cjs           长图 DOM 渲染模板
│   └── 周报长图.png             成品长图
├── config/                      集中业务配置
│   └── league.json              联盟默认参数、6 检查点时间表、EdgeOne 部署配置
├── src/                         按单一职责拆分的 Python 核心模块
│   ├── cli.py                   统一命令行入口（python -m src.cli <command>）
│   ├── sync.py                  全流程串联编排（fetch → build → pbp → long → deploy）
│   ├── common/                  共享常量、配置/.env、原子 IO、脱敏协议、诊断摘要与结构化日志
│   ├── espn/                    ESPN 抓取、检查点窗口、凭据体检与归档
│   ├── league/                  league.json 构建、比分对账、diff、红黑榜与放行 CLI
│   ├── models/                  季后赛概率与种子枚举模型
│   ├── pbp/                     nflverse parquet 缓存、基线重建、PBP 刷新与确定性导出器（pbp_export.py）
│   └── deploy/                  腾讯云 EdgeOne Makers 一键部署、zip 打包与凭据防泄露校验
├── fetch_espn_auto.py           ESPN 抓取入口（兼容薄壳 → src/espn/，计划于 Task 7 清理）
├── build_league_from_raw.py     league.json 转换入口（兼容薄壳 → src/league/，计划于 Task 7 清理）
├── odds_model.py                概率模型入口（兼容薄壳 → src/models/，计划于 Task 7 清理）
├── pbp_refresh.py               PBP 刷新入口（兼容薄壳 → src/pbp/，计划于 Task 7 清理）
├── release_check.py             放行体检入口（兼容薄壳 → src/league/，计划于 Task 7 清理）
├── _pack_deploy.py              部署打包入口（兼容薄壳 → src/deploy/，计划于 Task 7 清理）
├── tests/                       离线单元测试与回归套件（Python unittest + Node test）
├── espn_raw/                    ESPN 原始响应存档（最近一次）
├── AGENTS.md                    跨平台开发与 Agent 工程约束
├── pyproject.toml               Python 项目元数据、Ruff 与 Pyright 配置
├── eslint.config.mjs            JS / CJS 静态检查规则（ESLint Flat Config）
├── .prettierrc.json             JS / CJS 代码格式化配置
├── jsconfig.json                JS 类型检查配置（TypeScript checkJs）
├── types/globals.d.ts           浏览器页面全局声明（供长图脚本类型检查）
├── requirements.txt             Python 运行时依赖
├── package.json                 Node 依赖与开发脚本（长图生成与静态门禁）
├── .env.example                 环境变量清单（需设置的密钥）
└── COLLABORATION.md             协作与权限说明（含如何授予协作者权限）
```

---

## 2. 快速开始

### 2.1 仅预览网页（无需密钥）

```bash
python3 -m http.server 8765 --bind 127.0.0.1 --directory preview-fusion
# 或使用 npm script：npm run preview
# 浏览器打开 http://127.0.0.1:8765/
```

站点直接读取 `preview-fusion/data/` 中已生成的数据，无需联网或凭据。

### 2.2 同步最新 ESPN 数据（需要凭据）

**凭据**：私有联盟需要两个 Cookie 值（`ESPN_SWID`、`ESPN_S2`）；若使用腾讯云 EdgeOne Makers 一键部署，还需 `EDGEONE_API_TOKEN`。运行环境变量优先级最高（兼容 Windows / WorkBuddy 用户级环境变量）；若未预先导出且项目根目录存在 `.env`（复制 `.env.example` 修改），`python -m src.cli`（及兼容薄壳）会在启动时自动读取兜底，不会打印、写入或缓存这些值。

```bash
# 0. 初始化本地 Python 虚拟环境与 Node 依赖（macOS / Linux；Windows 将 .venv/bin 换为 .venv\Scripts）
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install "ruff>=0.9.0" "pyright>=1.1.390"  # 可选：本地 lint 与类型检查
npm install

# 1. 自检凭据（只报状态，不显示值）与放行逻辑自检
.venv/bin/python -m src.cli fetch --check-credentials
.venv/bin/python -m src.cli check --self-test

# 2. 推荐：一条命令串联全流程（fetch → build → pbp → long → 可选 deploy/pack）
.venv/bin/python -m src.cli sync --root . --deploy --dry-run
.venv/bin/python -m src.cli sync --root . --deploy

# 3. 也可以分步按需执行（参数与原有根目录薄壳 100% 兼容）：
.venv/bin/python -m src.cli fetch --root . --season 2026 --week 14
.venv/bin/python -m src.cli build --root . --checkpoint <A|B|C|D|E|F>
.venv/bin/python -m src.cli pbp --root . --season 2026 --week 14

# 4. 重建周报长图（干跑校验 / 正式生成）
node preview-fusion/build-long.cjs --root=. --dry-run
node preview-fusion/build-long.cjs --root=. --force

# 5. 一键部署至 EdgeOne Makers（或生成兼容 zip 兜底包）
.venv/bin/python -m src.cli deploy --dry-run
.venv/bin/python -m src.cli deploy
.venv/bin/python -m src.cli pack

# 6. 查看结构化同步日志、调度漂移与失败原因（支持读 logs/ 或 sync-status.json）
.venv/bin/python -m src.cli logs --limit 10
.venv/bin/python -m src.cli logs --source status --failed-only
```

发布前建议运行 `.venv/bin/python -m src.cli check` 做一致性校验；原有根目录薄壳脚本在 Task 7 清理前仍可继续使用。

### 2.3 代码检查、格式化与回归测试（提交前门禁）

```bash
# 单独运行 Python / 前端离线单测
npm run test:py
npm run test:js

# 一键跑通 Python（Ruff + Pyright）、JS（ESLint + Prettier + tsc）、单测、放行自检与长图干跑
npm run check:all
```

### 2.4 GitHub Actions 云端自动化与配置清单

仓库已内置 [ci.yml](.github/workflows/ci.yml) 与 [sync-and-deploy.yml](.github/workflows/sync-and-deploy.yml)，合入 `prod` 后即可摆脱本地 Windows 开机限制、在 GitHub Linux Runner 自动完成 6 检查点同步与 EdgeOne 上线：

1. **配置 GitHub Secrets**（仓库页面 → `Settings` → `Secrets and variables` → `Actions` → `New repository secret`）：
   - `ESPN_SWID`：ESPN Cookie `SWID`
   - `ESPN_S2`：ESPN Cookie `espn_s2`
   - `EDGEONE_API_TOKEN`：腾讯云 EdgeOne Makers 控制台生成的 CI/CLI API Token
   - 注：工作流失败时会通过 GitHub Actions 原生通知提醒，并在 Step Summary 与 `logs/` Artifact 中给出具体阶段和原因。
2. **定时计划（对齐 `config/league.json` 6 检查点，错峰防阻塞 + 窗口内重试）**：
   - `A` 开新周：周四 18:07 / 19:07 BJT（`10:07 / 11:07 UTC`）
   - `B` 周四夜赛：周五 12:02 / 13:02 / 14:02 BJT（`04:02 / 05:02 / 06:02 UTC`）
   - `C` 周日下午场：周一 08:52 / 09:52 / 10:52 BJT（`00:52 / 01:52 / 02:52 UTC`）
   - `D` 周日夜赛：周一 12:37 / 13:37 / 14:37 BJT（`04:37 / 05:37 / 06:37 UTC`）
   - `E` 周一夜赛：周二 12:37 / 13:37 / 14:37 BJT（`04:37 / 05:37 / 06:37 UTC`）
   - `F` 全周收官：周二 20:07 / 21:07 BJT（`12:07 / 13:07 UTC`）
   - **可观测与 PBP 防限流**：工作流自动注入原生 `GITHUB_TOKEN`（PBP 拉取遇到 403/429 还会自动切换 GitHub Releases 直链下载）；每次运行都会计算调度漂移（`scheduleDriftMin`）、生成 Step Summary 诊断表格、上传 `logs/` 目录（含 `sync-summary.json` 与滚动 `sync-history.jsonl`，保留 30 天），并在 `prod` 正式变更或异常时同步更新只读状态快照 `preview-fusion/data/sync-status.json`。
3. **测试、手动触发与准点外部触发（可选）**：
   - GitHub `schedule` 仅在默认分支（`prod`）生效，且免费队列高峰期可能延迟或丢点；在 **Actions → Sync ESPN & Deploy EdgeOne → Run workflow** 可随时选 `dev` 或 `prod` 分支手动触发（在 `dev` 测试推荐勾选 `dry_run=true`，或将 `deploy_env` 设为 `preview` 验证 EdgeOne 预览环境，且仅 `prod` + `production` 会回写仓库）。
   - 若需要严格准点触发，可用免费外部定时服务（如 **cron-job.org** 或 Cloudflare Workers Cron）按 6 检查点调用 GitHub `workflow_dispatch` API，与内置 `schedule` 形成双保险。
   - 云端 Runner 会自动安装 `fonts-noto-cjk` 中文字体保证长图中文清晰，缓存 `_pbp_cache/` 加速；数据或长图有变化时会自动附带 `[skip ci]` 回写 `prod` 并部署上线。

---

## 3. 数据来源与许可

| 内容 | 来源 | 许可 / 权利 |
| --- | --- | --- |
| 赛程、比分、战绩、排名、球员资料与头像/队徽 | ESPN（ESPN Fantasy、ESPN CDN） | 专有数据源；权利归 ESPN 及相应权利人所有。本站仅作非商业性信息整理与展示。 |
| 逐档比赛与胜率曲线（Play-by-Play / Win Probability） | nflverse-data 开放数据仓库 | 数据依 **CC BY 4.0** 使用：<https://github.com/nflverse/nflverse-data> |
| nflverse 软件包 | nflverse 项目 | 源代码依 **MIT License** 开源：<https://github.com/nflverse/nflverse> |
| 概率模型、胜率估计、图表与站内前端 | 本联盟自行开发 | 见下方「权利与免责」 |

**本项目代码未附带开源许可证**：保留所有权利。协作者可在授权范围内参与开发，但不因协作而自动获得再分发或商用授权。第三方数据仍受其各自许可约束。

---

## 4. 权利与免责

1. 本项目为**独立、非官方**的范特西竞技社群项目，与 NFL、ESPN、nflverse 无任何隶属、授权、赞助或背书关系。球队与球员名称、标识仅用于赛事信息呈现。
2. 本站全部内容仅供范特西竞技研究与个人信息参考，**不构成任何投注建议、投资意见或投注协议**，亦不保证数据的完整性与实时性。
3. 任何依据本站信息作出的决策，其后果由使用者自行承担。
4. ESPN Cookie 属于个人凭据，请仅在你自己的运行环境中配置，切勿提交到版本库或分享给他人。

---

## 5. 协作

如何把协作者加入仓库并授予权限，见 [COLLABORATION.md](COLLABORATION.md)。

### 5.1 双分支开发与发布机制（`dev` / `prod`）

为保证线上稳定并降低调试排查成本，仓库采用 **`dev`（开发） + `prod`（生产稳定）** 双分支隔离：

| 分支 | 定位 | 操作规则 |
| --- | --- | --- |
| `prod` | 生产稳定分支（部署与定时同步默认跟踪此分支；初始与上游 `main` 一致） | 只接受已验证的 `dev → prod` 合并，不直接提交未测试代码 |
| `dev` | 日常开发与重构分支 | 所有代码改动、离线门禁校验（`npm run check:all`）与本地复现均在此完成 |

**标准发版与一键回滚流程**：

1. **发版合并**：开发在 `dev` 完成并全部校验通过后，由开发者通知在 GitHub 发起 **`dev` → `prod`** Pull Request，选择 **Create a merge commit** 合并，使每次上线对应一个独立合并节点。
2. **一键回滚**：若合并到 `prod` 后线上或定时任务出现异常，无需自行 debug，直接在 GitHub 对应 PR 页面点击 **Revert** 生成回滚 PR 并合并；或在本地执行：
   ```bash
   git checkout prod
   git revert -m 1 HEAD
   git push origin prod
   ```
   即可立即回退至上一个稳定版本。
3. **CI 门禁保障**：每次对 `dev` / `prod` 发起 Pull Request 或推送时，[ci.yml](.github/workflows/ci.yml) 会自动跑通 `npm run check:all`，确认全项绿勾后再合并上线。

---

## 6. 重构与演进路线图

核心原则：**向下兼容现有 Windows / WorkBuddy 调用契约，同时让底层架构彻底去平台化，向 Linux / 容器化与易扩展演进。**

- [x] **Task 1：跨平台底座、双分支协作规范与静态检查门禁**
  - 建立 `dev` / `prod` 双分支开发发版与一键回滚机制，新增团队规范 [AGENTS.md](AGENTS.md)
  - 完善 `requirements.txt`（补齐 `requests`）与根目录 `package.json` / `package-lock.json`（`puppeteer-core`、`sharp`）
  - `fetch_espn_auto.py` 支持「进程环境变量优先 + 根目录 `.env` 自动兜底」
  - 移除 `preview-fusion/longreport.cjs` 与 `_pack_deploy.py` 的 Windows 硬编码路径，支持跨平台探测与 `--root` / `--out` 覆盖；修复 `release_check.py --self-test` 跨周兼容
  - 接入 Python（`ruff` + `pyright`）与 JS（`ESLint` + `Prettier` + `jsconfig.json`/`tsc`）门禁与 `npm run check:all`，完成存量 `.py` / `.js` / `.cjs` 代码格式化展开
- [x] **Task 2：离线回归测试与自动化门禁**
  - 基于脱敏离线 fixture 补齐 `fetch_espn_auto`、`release_check`、`build_league_from_raw`、`odds_model`、`_pack_deploy`（Python `unittest`）与 `seat-status`、`weekly-report`、`fusion`、`dual-sync`、`pbp-chart` 及数据快照校验（Node `node --test`）
  - 接入 `npm run test:py` / `npm run test:js` 并纳入 `npm run check:all` 一键提交前门禁
- [x] **Task 3：共享核心抽离与模块分层**
  - 集中业务配置至 `config/league.json`（默认联盟参数、6 检查点时间表与赛制常量）
  - 按最小可测试单元将 6 个根目录大脚本拆分为 `src/common/`、`src/espn/`、`src/league/`、`src/models/`、`src/pbp/`、`src/deploy/`，消除重复常量、原子写盘、`.env` 加载与协议输出逻辑
  - 根目录保留薄壳兼容入口，保证现有 CLI 参数、退出码、`SYNC_RESULT` / `RELEASE_RESULT` JSON 契约与 Windows / WorkBuddy 调用 100% 兼容，并补齐 `src/common` 与 `src/pbp` 离线单测
- [x] **Task 4：统一 CLI、EdgeOne 一键部署与收编遗留目录**
  - 在 `config/league.json` 集中记录腾讯云 EdgeOne Makers 部署配置（项目 `jumang-fantasy-football-league`、自定义域名 `jumangfantasyfootball.cn`、`area: "chinese-mainland"`、`production` 环境）
  - 新增统一包入口 `src/cli.py`（`python -m src.cli <fetch|build|odds|pbp|check|pack|deploy|sync>`）与串联编排器 `src/sync.py`，提供跨平台单入口与全流程串联命令，保持参数、退出码、`SYNC_RESULT` / `RELEASE_RESULT` 契约及 `os.environ` > `.env` 优先级兼容
  - 新增 `src/deploy/edgeone.py`：复用 `pack.py` 的白名单文件清单与凭据防泄露门禁组装干净发布目录，调用 EdgeOne CLI（`EDGEONE_API_TOKEN` 环境变量，支持 `--dry-run`，不打印密钥）实现一键部署，同时保留 zip 打包兜底
  - 将 `_s5_check/pbp_export.py` 收编至 `src/pbp/` 并移除 `_s5_check/` 遗留目录，同步补齐离线单测与文档
- [x] **Task 5：GitHub Actions 门禁 CI 与云端定时轮询自动部署**
  - 新增 [.github/workflows/ci.yml](.github/workflows/ci.yml)：PR 与 `dev`/`prod` 分支推送自动执行 `npm run check:all` 门禁
  - 新增 [.github/workflows/sync-and-deploy.yml](.github/workflows/sync-and-deploy.yml)：按 `config/league.json` 6 检查点错峰 UTC 计划自动触发抓取、构建、长图渲染（Ubuntu + Chromium + `fonts-noto-cjk`）与 EdgeOne 自动部署，支持 `workflow_dispatch`（含 `deploy_env=preview` 安全演练）、`_pbp_cache/` 缓存、数据变更带 `[skip ci]` 回写 `prod`
  - 修复 nflverse PBP 下载在共享 Runner 触发 403 限流问题：`src/pbp/nflverse.py` 支持 `GITHUB_TOKEN` 认证 + GitHub Releases 直链回退 + 本地缓存三层兜底
  - 新增 `src/common/summary.py` 与 `--summary-json`：每次同步输出 `$GITHUB_STEP_SUMMARY` 诊断面板并上传 30 天结构化日志 Artifact
  - 补齐 `README.md` 配置与外部准点触发指引，并新增 `tests/test_workflows.py` 离线校验 cron 时间表与工作流安全守卫
- [x] **Task 6：完整日志与可观测性系统**
  - 新增共享模块 `src/common/logging.py`：本地与云端统一的结构化 JSONL 滚动日志（`logs/sync-history.jsonl`，保留最近 50 条）、全字段递归凭据脱敏、阶段耗时与调度漂移统计（`scheduleDriftMin`：实际启动时刻 vs 检查点目标时刻）
  - 新增 `python -m src.cli logs` 终端查询子命令（支持 `--source jsonl|status`、`--limit`、`--failed-only`、`--json`），并在 Step Summary 直观提示超时 30 分钟以上的调度漂移
  - 支持在 `prod` 同步变更或失败时更新脱敏只读健康快照 `preview-fusion/data/sync-status.json`（最近 20 条历史，通过 `pack.py` 凭据扫描门禁），并补齐 `tests/test_logging.py` 离线单测
- [x] **数据同步与 PBP 图表缺陷修复（同周胜率刷新 + 赛段横轴窗口）**
  - 修复 `src/league/builder.py` 同周同步遗漏刷新 ESPN `winProbability` 的缺陷（抽离 `sync_win_probability`，含数值不变不刷时间戳的 `NO_CHANGE` 幂等保护与 `hold` 冻结保护），并在 `src/league/diff.py` 输出胜率变更摘要
  - 修复 `src/pbp/pbp_export.py` 与 `preview-fusion/pbp-chart.js` 未导出/未读取 `pbpCurve.windows` 导致横轴缺失比赛时间窗的问题，并在 `src/pbp/refresh.py` 缺窗口时自动触发重算补齐
- [ ] **Task 7：停用本机定时任务并清理根目录 6 个兼容薄壳（待 PR #3 合入且云端首测上线后）**
  - 待 PR #3 合入 `prod`、GitHub Actions 云端实测跑通上线 1 次且确认停用本机 Windows WorkBuddy 定时任务后，彻底删除根目录 `fetch_espn_auto.py` 等 6 个兼容薄壳脚本，实现根目录零散 `.py` 归零
