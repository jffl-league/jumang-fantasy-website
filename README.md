# 巨蟒橄榄球范特西联盟 · 周报站与数据链路

JFFL（巨蟒橄榄球范特西联盟）周报静态站及 ESPN / NFLverse 数据同步链路。本项目为**独立非官方**的范特西竞技社群项目，与 National Football League (NFL)、ESPN 及 nflverse 项目无任何隶属、授权、赞助或背书关系。

---

## 1. 项目结构

```
JFFL-Fantasy-Web/
├── .github/workflows/           GitHub Actions 自动化工作流
│   ├── ci.yml                   PR / 分支门禁 CI（运行 npm run check:all）
│   ├── deploy-site.yml          静态站轻量部署（合入 prod 自动发布、同步后接力上线、手动发布）
│   ├── sync-data.yml            6 检查点云端定时数据同步、长图渲染与 prod 数据回写
│   └── sync-and-deploy.yml      一站式手动入口（复用 sync-data → deploy-site，兼容原 SCF 调用）
├── preview-fusion/              静态站源码（经 Vite 构建至 dist/ 发布）
│   ├── index.html               主页面入口（双皮肤：荣耀版 / 经典版）
│   ├── entries/                 Vite MPA ESM 入口（main.js / atlas.js）
│   ├── shared/                  多页共享工具与导航壳层（utils.js / site-nav.js）
│   ├── favicon.ico / manifest.json / sw.js / pwa.js  多端网站图标与 PWA 安装/缓存入口
│   ├── *.js / *.css             模块化前端逻辑（app / standings / match-detail / pbp-chart / pbp-legacy / pbp-svg 等）与样式
│   ├── assets/                  Logo、多尺寸图标（icons/）、队标、手册 PDF、二维码
│   ├── data/                    已生成的联盟数据（站点直接读取）
│   │   ├── leagues.json         多盟注册清单（供顶部联盟切换器读取）
│   │   ├── league.json          精英盟快照：球队、阵容、积分、赛果、预计分与 ESPN 实时胜率
│   │   ├── pbp-snapshot.json    逐档胜率曲线、赛段横轴时间窗与关键事件
│   │   ├── pbp-manifest.json    快照哈希门禁
│   │   ├── friend-report.json   红黑榜
│   │   ├── bye-weeks.json       轮空周配置
│   │   ├── sync-status.json     可选只读同步健康状态快照（由 --write-status 生成）
│   │   ├── rookie/              新人盟独立数据目录（含专属 league.json / friend-report / 周报长图等）
│   │   └── salarycap/           工资帽盟独立数据目录（含专属 league.json / friend-report / 周报长图等）
│   ├── atlas/                   球员数据图鉴多页前端（index.html / atlas.css / scoring.js / radar.js / k-cards.js / panels-offense.js / panels-defense-k.js / app.js）
│   │   └── data/                球员图鉴 2026 常规赛 8 位置分片与索引（atlas-index.json + players-*.json）
│   ├── build-long.cjs           周报长图增量构建入口（支持 --league=<slug>）
│   ├── longreport.cjs           长图 DOM 渲染模板
│   └── 周报长图.png             精英盟成品长图
├── config/                      集中业务配置（双层规则体系）
│   ├── rules/common.json        全盟共同默认规则（检查点、槽位、计分、平分、席位阈值、部署目标）
│   ├── leagues/                 单盟差异覆写配置（elite.json / rookie.json / salarycap.json）
│   └── league.json              联盟索引与向后兼容入口
├── src/                         按单一职责拆分的 Python 核心模块
│   ├── cli.py                   统一命令行入口（python -m src.cli <discover|add-league|bootstrap|init|fetch|build|odds|pbp|atlas|check|pack|deploy|sync|logs>）
│   ├── sync.py                  全流程串联编排（fetch → build → pbp → long → deploy）
│   ├── common/                  共享常量、配置/.env、原子 IO、脱敏协议、诊断摘要与结构化日志
│   ├── espn/                    ESPN 抓取、检查点窗口、凭据体检与归档
│   ├── league/                  league.json 初始化与构建（builder / format_rules / matchups / identity / roster / reconcile）
│   ├── models/                  季后赛概率与种子枚举模型（standings / clinch / odds）
│   ├── scoring/                 多盟 JFFL 计分规则解析、scoring.json 导出与纯函数计分器
│   ├── pbp/                     nflverse parquet 缓存、基线重建、抽取/文案/模拟评估器与 PBP 导出
│   ├── atlas/                   球员数据图鉴管道（inspect 体检 / ratings 7 档评级 / positions / aggregators / builder）
│   └── deploy/                  腾讯云 EdgeOne Makers 一键部署、zip 打包与凭据防泄露校验
├── tests/                       离线单元测试与回归套件（Python unittest + Node test）
├── espn_raw/                    ESPN 原始响应存档（最近一次）
├── dist/                        Vite MPA 生产构建产物（bundles/ 哈希资源 + 运行时数据，不入库）
├── vite.config.mjs              Vite 多页构建与静态资产复制配置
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

### 1.1 核心能力与工程保障

- **跨平台去硬编码与凭据隔离**：全面兼容 Linux、macOS 与 Windows 路径及 Chrome / Chromium 自动探测；进程环境变量优先级高于 `.env`，零凭据打印、落盘或入库。
- **多端图标与 PWA 安装入口**：基于品牌深底生成 `favicon.ico`、`favicon-32x32.png`、`apple-touch-icon.png` 及 PWA 192/512/maskable 图标；提供 `manifest.json`、`sw.js`（数据 Network-First、静态资源 SWR）与 `pwa.js`，在 `<head>` 提前捕获 `beforeinstallprompt` 避免脚本竞态，并在顶部工具栏皮肤切换按钮左侧提供全端安装入口（桌面/Android Chrome & Edge 原生一键弹窗与手动兜底指引、iOS Safari、iOS Chrome 及 macOS Safari 添加到程序坞指引），已安装或独立模式启动时自动隐藏。
- **双层规则与多盟架构**：通过 `config/rules/common.json`（共同规则）+ `config/leagues/<slug>.json`（单盟覆写，自动单源发现与 `order` 排序、省略冗余 `paths`）经 `src/common/config.py` `deep_merge` 生成 `effectiveRules`；支持 `python -m src.cli discover` 自动探测账号下联盟与赛制兼容性、`add-league --bootstrap` 单命令自动建档并冷启动（`fetch` 冷启动无基线时自动探测当前周次）；后端按盟隔离 `espn_raw/` 与 `data/<slug>/` 并共享 `_pbp_cache/`；前端以单一 `preview-fusion/` 主干驱动规则与赛制自适应（单/多分区、保级开关、槽位映射），通过 `data/leagues.json` 与顶部切换器（支持 `?league=<slug>` 与移动端横向滑动）在精英盟、新人盟与工资帽盟间无缝切换，并支持 `build-long.cjs --league=<slug>` 按盟生成周报长图。
- **冷启动与权威构建引擎**：支持 `python -m src.cli init` / `bootstrap` 直接从 ESPN `mSettings` / `mTeam` / `mSchedule` 冷启动初始化新盟数据，内置球队身份、纯净阵容、真实比分、本地化队标及红黑榜赛前 `SKIP` / 赛后重算时序守卫。
- **配置集中与统一流水线**：`config/league.json` 与 `config/rules/` 集中维护联盟参数、6 检查点与 EdgeOne 部署目标（`jumang-fantasy-football-league` / `jumangfantasyfootball.cn` / `chinese-mainland`）；根目录零散 `.py` 兼容脚本已全面清零，`python -m src.cli` + `src/sync.py` 为唯一全流程 CLI 入口（CI/CD 支持 `--all-leagues` 批量同步后单次打包部署至 EdgeOne），`src/deploy/edgeone.py` 复用 `pack.py` 白名单与凭据防泄露门禁实现一键部署（保留 zip 打包兜底）。
- **数据质量与图表同步**：同周同步自动刷新 ESPN 实时胜率（含数值未变不刷时间戳的 `NO_CHANGE` 幂等保护与 `hold` 冻结保护）并在 diff 报告呈现；`pbp_export.py` 导出赛段横轴时间窗，`pbp-chart.js` 自动渲染并在缺窗时重算补齐；全面兼容 W15–W17 季后赛（自动填充 `playoffs.officialMatchups` 与 `playoffs.consolationMatchups`，通过 `lockedPlayoffSeeds` 锁定常规赛最终种子以防季后赛 BYE 调整污染排位，配套 `#8` 首轮轮空阶梯式相邻排位/保级赛程树 `consolation-ladder.js`——严格按无序精确队对匹配 ESPN 赛果、未匹配场次暂不更新并自动推演后续轮次，以及轮空单侧对局与可变场次校验）；nflverse 拉取支持 `GITHUB_TOKEN` + Releases 直链 + 本地缓存三层兜底。
- **日志与可观测性**：`logs/sync-history.jsonl` 滚动日志（保留最近 50 条）、全字段递归凭据脱敏、阶段耗时与调度漂移统计（`scheduleDriftMin`）、GitHub Actions Step Summary 诊断面板，以及只读健康快照 `preview-fusion/data/sync-status.json`（保留最近 20 条，页面页脚自动读取展示最近 5 条云端同步健康状态）。
- **离线回归与提交前门禁**：`npm run check:all` 一键覆盖 Ruff、Pyright、ESLint、Prettier、`tsc --noEmit`（`NodeNext`）、Python/前端离线单测、`python -m src.cli check --self-test --all-leagues` 与 `build-long.cjs --dry-run`。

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

**凭据**：私有联盟需要两个 Cookie 值（`ESPN_SWID`、`ESPN_S2`；若新人盟使用独立账号，可另配 `ROOKIE_ESPN_SWID`、`ROOKIE_ESPN_S2`）；若使用腾讯云 EdgeOne Makers 一键部署，还需 `EDGEONE_API_TOKEN`。运行环境变量优先级最高；若未预先导出且项目根目录存在 `.env`（复制 `.env.example` 修改），`python -m src.cli` 会在启动时自动读取兜底，不会打印、写入或缓存这些值。

```bash
# 0. 初始化本地 Python 虚拟环境与 Node 依赖（macOS / Linux；Windows 将 .venv/bin 换为 .venv\Scripts）
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install "ruff>=0.9.0" "pyright>=1.1.390"  # 可选：本地 lint 与类型检查
npm install

# 1. 自检凭据（只报状态，不显示值）、探测账号下新盟与全盟放行逻辑自检
.venv/bin/python -m src.cli fetch --check-credentials
.venv/bin/python -m src.cli discover
.venv/bin/python -m src.cli check --self-test --all-leagues

# 1.5 一条命令自动建档并冷启动新 H2H 联盟（先 --dry-run 预览）
.venv/bin/python -m src.cli add-league --slug <slug> --league-id <id> --dry-run
.venv/bin/python -m src.cli add-league --slug <slug> --league-id <id> --bootstrap

# 2. 推荐：一条命令串联全流程（fetch → build → pbp → long → 可选 deploy/pack；支持多盟）
.venv/bin/python -m src.cli sync --root . --all-leagues --deploy --dry-run
.venv/bin/python -m src.cli sync --root . --all-leagues --deploy

# 3. 也可以分步按需执行（可通过 --league <slug> 指定联盟，默认 elite）：
.venv/bin/python -m src.cli fetch --root . --season 2026 --week 14
.venv/bin/python -m src.cli build --root . --checkpoint <A|B|C|D|E|F>
.venv/bin/python -m src.cli pbp --root . --season 2026 --week 14
.venv/bin/python -m src.cli atlas inspect --season 2026 --offline
.venv/bin/python -m src.cli atlas build --season 2026 --offline
.venv/bin/python -m src.cli bootstrap --root . --league <slug> --dry-run

# 4. 重建周报长图（干跑校验 / 正式生成；支持 --league=<slug>）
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

发布前建议运行 `.venv/bin/python -m src.cli check` 做一致性校验；所有 Python 子命令统一通过 `python -m src.cli` 调用。

### 2.3 代码检查、格式化与回归测试（提交前门禁）

```bash
# 单独运行 Python / 前端离线单测
npm run test:py
npm run test:js

# 一键跑通 Python（Ruff + Pyright）、JS（ESLint + Prettier + tsc）、单测、放行自检与长图干跑
npm run check:all
```

### 2.4 GitHub Actions 云端自动化与配置清单

仓库已内置职责分离的自动化工作流，兼顾前端秒级发布与数据定时同步：

- [ci.yml](.github/workflows/ci.yml)：PR / 分支质量门禁（运行 `npm run check:all`）。
- [deploy-site.yml](.github/workflows/deploy-site.yml)（**Deploy Static Site**）：纯静态站轻量部署（约 20 秒，无需安装 Python 第三方库或 Chromium）。每次 PR 合入 `prod`（涉及 `preview-fusion/**`、`config/league.json`、`src/deploy/**`）即**自动部署上线**；也可手动 `Run workflow` 指定 `production` / `preview`，并会在 `Sync ESPN Data` 推送新数据后通过 `workflow_run` 自动接力发布。
- [sync-data.yml](.github/workflows/sync-data.yml)（**Sync ESPN Data**）：负责 6 检查点 `schedule` 定时同步与 `bootstrap` 冷启动，完成 ESPN / PBP 抓取、周报长图渲染并将变更回写 `prod`。
- [sync-and-deploy.yml](.github/workflows/sync-and-deploy.yml)（**Sync ESPN & Deploy EdgeOne**）：保留为低频一站式手动入口（串联 `sync-data` → `deploy-site`，不含重复 `schedule`），并保持原文件名与参数向后兼容。

1. **配置 GitHub Secrets**（仓库页面 → `Settings` → `Secrets and variables` → `Actions` → `New repository secret`）：
   - `ESPN_SWID`：精英盟 ESPN Cookie `SWID`
   - `ESPN_S2`：精英盟 ESPN Cookie `espn_s2`
   - `ROOKIE_ESPN_SWID` / `ROOKIE_ESPN_S2`：新人盟 ESPN Cookie（若不同账号）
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
   - 仅部署前端修改：可在 **Actions → Deploy Static Site → Run workflow** 手动选择 `production` / `preview`；或直接将前端 PR 合入 `prod`，即可自动触发部署。
   - GitHub `schedule` 仅在默认分支（`prod`）生效，且免费队列高峰期可能严重延迟或丢点（云端 `schedule` 触发已自动附带 `--allow-delayed`，即使迟到超过 3 小时也会回溯至最近检查点完成同步，不再静默空跑）；在 **Actions → Sync ESPN Data**（或一站式 **Sync ESPN & Deploy EdgeOne**）可随时选 `dev` 或 `prod` 分支手动触发（在 `dev` 测试推荐勾选 `dry_run=true` 或将 `deploy_env` 设为 `preview`，且仅 `prod` + `production` 会回写仓库）。
   - **准点触发方案**：推荐使用 **腾讯云 SCF 云函数定时触发**（选中国香港或新加坡地域，按 6 检查点北京时间调用 `POST https://api.github.com/repos/jffl-league/jumang-fantasy-website/actions/workflows/sync-data.yml/dispatches`，请求体推荐 `{"ref": "prod"}`），与仓库内置 `schedule` 形成双保险（亦可选 cron-job.org 等外部定时服务）。注意 `sync-data.yml` 仅接收 `mode` / `league` / `dry_run` / `force` / `checkpoint` / `week` 6 个可选参数，若旧 SCF 请求体显式传入了 `deploy_env` 或 `deploy_always` 需一并删除以免触发 HTTP `422`；迁移过渡期间原 `sync-and-deploy.yml` 仍保持兼容。
   - 数据同步 Runner 会自动安装 `fonts-noto-cjk` 中文字体保证长图中文清晰，缓存 `_pbp_cache/` 加速；数据或长图有变化时会自动附带 `[skip ci]` 回写 `prod`，并由 `deploy-site.yml` 自动接力发布上线。

---

## 3. 数据来源与许可

| 内容 | 来源 | 许可 / 权利 |
| --- | --- | --- |
| 赛程、比分、战绩、排名、球员资料与头像/队徽 | ESPN（ESPN Fantasy、ESPN CDN） | 专有数据源；权利归 ESPN 及相应权利人所有。本站仅作非商业性信息整理与展示。 |
| 逐档比赛、胜率曲线、周统计与 Snap 出勤（PBP / stats_player / snap_counts） | nflverse-data 开放数据仓库 | 数据依 **CC BY 4.0** 使用：<https://github.com/nflverse/nflverse-data> |
| FTN Charting 战术标注（Play Action / Box / 漏接 / 对抗） | FTN Data（经 nflverse 分发） | 数据依 **CC BY-SA 4.0** 署名使用：<https://creativecommons.org/licenses/by-sa/4.0/> |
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

## 6. 待办事项

### 阶段 A：架构重构与性能优化（图鉴前置地基）

- [x] **Task 1：前端首屏与交互性能优化**
  - 移除纯静态默认下无效 `/api/league`、`/api/report` 串行探测（保留 `JFFL_ENABLE_EDGE_API` / `?edgeApi=1` 开关兼容）与 `pbp-seed.json` 默认阻塞；
  - `fetch` 由 `no-store` 改为 `no-cache` 恢复 HTTP 条件缓存，`league.json` 与 `bye-weeks.json` 并行拉取并按盟缓存；
  - PBP 快照加载改为空闲后台调度（`longreport.cjs` 显式等待就绪），并缓存静态曲线适配结果与 `_verifiedStatic` 快速校验路径；
  - PBP 曲线交互改用 `requestAnimationFrame` 节流、`getBoundingClientRect` 缓存及二分查找 `nearestPointIndex`；
  - 积分榜搜索增加 120ms 防抖且仅渲染当前激活 Tab，`resize` 增加 `rAF` 节流，底部脚本统一添加 `defer`。
- [x] **Task 2：抽离多盟 JFFL 真实计分引擎 + 巨型 Python 模块拆分**
  - 拆分 1,965 行巨型文件 `src/pbp/pbp_export.py` → 独立出 `src/scoring/`（`constants.py` / `rules.py` / `calculator.py`，解析 ESPN `scoringItems`、按联盟导出 `preview-fusion/data/<slug>/scoring.json` 并提供多盟纯函数计分与 P25/P90 计算）与 `src/pbp/` 子模块（`extractor.py` / `labels.py` / `play_scoring.py` / `simulation.py` / `evaluator.py`，`pbp_export.py` 瘦身至 ~570 行并保留全量兼容导出）；
  - 移除 `pyproject.toml` 对 `pbp_export.py` 的排除，实现全仓 Python Ruff + Pyright 零豁免检查，并新增 `tests/test_scoring.py`。
- [x] **Task 2b：拆分 `src/models/odds.py`（573 行）与 `src/league/builder.py`（514 行）为单一职责子模块**
  - `src/models/` 拆分为 `standings.py`（排序/剩赛/种子评估）、`clinch.py`（ESPN 模拟提取与严格数学边界判定）与 `odds.py`（主模拟入口与全量兼容导出）；
  - `src/league/` 将 `builder.py` 拆分为 `format_rules.py`（赛制与季后赛结构）、`matchups.py`（对局、实时胜率与预计分同步）与 `builder.py`（球队组装、总装与结构校验）。
- [x] **Task 3：引入轻量前端构建（Vite MPA 多页打包压缩）+ 多页站点壳层与门禁升级**
  - 接入 `vite.config.mjs`（多页 `dist/` + `bundles/` 内容哈希与压缩，保留 `preview-fusion/` 源码与 `build-long.cjs` 本地直跑兼容）及 `preview-fusion/entries/main.js`；
  - 抽出 `preview-fusion/shared/`（`utils.js` / `site-nav.js`），拆分 `preview-fusion/app.js`（→ `standings.js` / `match-detail.js` / 精简 `app.js`）与 `preview-fusion/pbp-chart.js`（→ `pbp-legacy.js` / `pbp-svg.js` / 精简 `pbp-chart.js`）；
  - 升级 `preview-fusion/sw.js`（`jffl-pwa-v2`，`bundles/` Cache-First、`/atlas/data/` SWR、动态 `/data/` Network-First）、`src/deploy/pack.py` / `edgeone.py` `--site-dir` 与 Vite `dist/` 打包过滤（排除 `*.cjs`）、`deploy-site.yml` Vite 构建步（`sync-data.yml` 与腾讯云 SCF 定时触发完全不变），并扩展 ESLint / Prettier / 单元测试。
- [x] **Task 4：扩展 nflverse 6+1 表数据源层 + 2026 常规赛数据完整性体检**
  - 升级 [src/pbp/nflverse.py](src/pbp/nflverse.py)，兼容保留原有 3 表默认行为的同时支持图鉴 `pbp`、`games`、`players`、`player_stats`（`stats_player_week_{season}`）、`pbp_participation`、`ftn_charting` 与 `snap_counts` 缓存，以及 `--offline` 离线与 HTTP 404 优雅降级；
  - 新增 `src/atlas/`（`inspect.py` / `cli.py`）与 `python -m src.cli atlas inspect --season 2026`，完成 2026 常规赛 14 周覆盖率校验（确认 `pbp`/`games`/`players`/`player_stats`/`ftn_charting`/`snap_counts` 全面就绪，`pbp_participation_2026` 上游未发布自动降级为 `pbp + ftn_charting + snap_counts` 联合统计）及离线单测 `tests/test_atlas_inspect.py`。

### 阶段 B：JFFL 球员数据图鉴全量上线（2026 常规赛 + 多盟动态 JFFL 计分）

- [x] **Task 5：图鉴公共数据管道与分位评级引擎（`src/atlas/`）**
  - 完成 `ratings.py`（7 档 `E–S+` / `N/A` / `BEST` 百分位与越界基准，含 `>=50` 人 `S+` 门槛与反向指标支持）、`positions.py`（8 位置归并 `QB/RB/WR/TE/DL/LB/DB/K`、合格池门槛及与 `scoring.calculator` 对齐的周度原子计数）、`aggregators.py`（DuckDB 逐档/FTN/Snap/赛程聚合）与 `builder.py`；
  - 实测离线导出 2026 W1–W14 全盟 **858** 名合格球员至 `preview-fusion/atlas/data/`（`atlas-index.json` + 8 个 `players-<pos>.json` 紧凑分片，单包 ~177 KB–1.06 MB），并写入多盟 JFFL 得分与实际上下限（P25 / P50 / P90）及 `tests/test_atlas_pipeline.py` 离线回归测试。
- [x] **Task 6：图鉴前端总览页与共享组件（`preview-fusion/atlas/`）**
  - 主站导航接入「球员图鉴」入口并新增 Vite MPA 入口 [preview-fusion/atlas/index.html](preview-fusion/atlas/index.html) 与 [preview-fusion/entries/atlas.js](preview-fusion/entries/atlas.js)，全面继承荣耀版 / 经典版双皮肤；
  - 新增前端计分镜像与动态评级重算引擎 [preview-fusion/atlas/scoring.js](preview-fusion/atlas/scoring.js)（支持 `精英盟` / `新人盟` / `工资帽盟` 实时重算实际得分及 P25/P90 并同步更新雷达下限/上限评级），以及全库姓名/8 位置（+工资帽 `DT/DE/LB/CB/S` 细分）/球队筛选总览页 [preview-fusion/atlas/app.js](preview-fusion/atlas/app.js)；
  - 完成通用双八维雷达图 [preview-fusion/atlas/radar.js](preview-fusion/atlas/radar.js)（`S+` 边界越界、`BEST` 标记、`N/A` 虚线桥接与交互查验）、K 六卡组件 [preview-fusion/atlas/k-cards.js](preview-fusion/atlas/k-cards.js) 及离线回归测试 `tests/frontend/atlas.test.mjs`。
- [x] **Task 7：进攻端 4 位置全量面板（QB / RB / WR / TE）**
  - 完成 [preview-fusion/atlas/panels-offense.js](preview-fusion/atlas/panels-offense.js)：QB 15 区域传球落点热图（尝试/完成率/码数/EPA/CPOE 切换）+ FTN 口袋/假跑/突袭拆解 + 头号接球手跳转、RB 七方向冲球通道 + 轻/重箱对抗与红区门线漏斗、WR/TE 15 区域目标热图 + YAC 超预期/漏接率/对抗接球与 `pbp_participation` 优雅降级说明，并纳入 `tests/frontend/atlas.test.mjs` 回归覆盖。
- [x] **Task 8：防守端 IDP 3 位置 + 踢球手 K 全量面板（DL / LB / DB / K）**
  - 完成 [preview-fusion/atlas/panels-defense-k.js](preview-fusion/atlas/panels-defense-k.js)：IDP（`DL/LB/DB` 兼容工资帽细类 `DT/DE/LB/CB/S`）出勤 Snap 比例与百档产出、防跑/防传与三档事件分布、`pbp_participation` 阵型/对位降级说明，以及 K 交互式球门落点 SVG、五档射程命中率、Dome/室外对比与按盟规则实时计算单脚得分明细，并扩展 `tests/frontend/atlas.test.mjs`。
- [x] **Task 9：全量 2026 数据对账校验、CC BY-SA 4.0 合规署名与上线验收**
  - 完成 `tests/frontend/atlas.test.mjs` 对 2026 全部 8 位置 **858 名球员 × 全联盟规则** 的 Python ↔ JS 得分与 `P25`/`P50`/`P90` 全集对账校验（误差 `<= 0.02`）、`<8` 场 `N/A` 边界、`<50` 池封顶 `S` 门槛与零 `NaN`/`Infinity` 校验；
  - 完善 [preview-fusion/atlas/index.html](preview-fusion/atlas/index.html) 与 [README.md](README.md) 的 **CC BY 4.0**（nflverse）+ **CC BY-SA 4.0**（FTN Charting）+ **MIT License** 合规署名及免责折叠声明；
  - 通过本机无头 Chrome 桌面端（1366×900）+ 移动端（390×844）针对 `dist/` 打包产物的端到端验收（主站 → 图鉴、8 位置切换、多盟切换、双皮肤切换、零报错与零横向溢出），并通过 `npm run check:all` 与 `deploy --site-dir dist --dry-run`。
- [x] **预计分差、红黑榜（Boom/Bust）与阵容弹窗校准**：
  - 修复前端 `slotDuel` 与周报 `report_full.py` 按展示精度取整后再求分差的舍入错位（`0.01` / `0.1`），并统一单侧已完赛与未开赛混排时的对决口径；对局预计分涨跌 `projectionChange` 改以 ESPN 原生赛前预计总分 `totalProjectedPoints` 为基准，消除赛中检查点波动造成的虚跌标红；
  - 对齐 `_reference` 逻辑修正 `sync_friend_report` 红黑榜：过滤累计/跨赛季分块与未开赛 `0.0` 占位块、过滤 `proj < 5.0` 与伤病 `0.0` DNP 误入 Bust、按 1 位小数对齐计算差值并默认平衡 6 Boom / 6 Bust；
  - 修复 `POSITION_MAP`/`DEFAULT_POSITION_MAP` IDP 位置映射、自由球员 `"FA"`、`build_roster` 离队球员剔除与本周轮空（BYE）球员预计分归零；同步补齐 `src/pbp/` IDP 位置识别、`has_week_activity` 过滤与单侧得分兜底，修复积分榜 `PF - PA` 净胜十分位舍入及完赛周报终局分差，并在 `match-detail.js` 按联盟 `rosterSlots` 与预计分降序对齐首发与替补展示。
- [x] **修复首发自由球员（`FA`）触发 PBP 快照导出失败及 EdgeOne 重试加固**：
  - 修复 `src/pbp/pbp_export.py` 遇自由球员首发（`nflTeam == "FA"` / `proTeamId == 0`，如新人盟 W15 `Jauan Jennings`）误报 `ValueError: Unmapped NFL team: FA` 的问题，改为放行 `pro_team_id = None`，并兼容完赛 DNP（空 `0.0` 块 / `IR`/`OUT` / `projected == 0`）与缺 `statSourceId=1` 且 `projected == 0` 的首发球员，同时保留非 `FA` 非法球队缩写与有预测完赛缺实际分块的严格校验；
  - 对齐 `src/pbp/baseline.py` 的 `proTeamId == 0` 归一化为 `"FA"`，限定 `src/pbp/play_scoring.py` D/ST 吉祥物名称兜底仅对 `D/ST` 生效，并在 `src/league/reconcile.py` 中排除自由球员进入 `missingBlocks`；
  - 加固 `src/deploy/edgeone.py`：默认瞬态网络重试由 2 次提升至 4 次（最多 5 次尝试，指数退避 `10s / 20s / 40s / 60s`，新增 `--max-retries` 与单次 180s 超时捕获），扩展 Node/undici/EdgeOne 常见网络波动特征及 `check and set region failed` 识别；对疑似被 CLI 吞错掩盖的裸 `Invalid EDGEONE_PAGES_API_TOKEN` 复核重试 1 次（其它鉴权失败快速失败），补充离线单测。
### 阶段 C：腾讯云自托管后端化与双环境运维

- [x] **支持 Linux 仓库外凭据目录 `/etc/jffl/env.d/*.env` 加载**：
  - 升级 [src/common/config.py](src/common/config.py) 的 `load_dotenv_if_present`，按 **`进程环境变量 > /etc/jffl/env.d/*.env（支持 JFFL_ENV_DIR 覆盖，按文件名字典序）> 项目根目录 .env`** 注入凭据；
  - 目录缺失或无权限（如普通开发账号）时静默跳过，模板空值占位不覆盖后续回退，并补充离线单元测试 [tests/test_fetch_espn_auto.py](tests/test_fetch_espn_auto.py)。
- [x] **升级数据存储层至 SQLite 3（WAL 模式）**：
  - 新增 [src/db/](src/db/)（`schema.py` / `store.py` / `ingest.py` / `cli.py`）与统一 CLI `python -m src.cli db ingest|status`；
  - 支持多盟文档库、历史周次快照留存（`league_snapshots`）、858 名球员结构化索引检索（`atlas_players`）与同步运行记录（`sync_runs`），保留现有 JSON 落盘兼容并补充离线单元测试 [tests/test_db.py](tests/test_db.py)。
- [x] **新增 FastAPI 后端服务、PM2 双环境托管与回滚发布器**：
  - 新增 [src/server/](src/server/)（`app.py` / `cli.py`）与 `python -m src.cli serve`，提供 `/api/health`、`/api/leagues`、`/api/league/{slug}`、`/api/report/{slug}`、`/api/pbp/{slug}`、`/api/atlas/players`、`/api/snapshots/{slug}`、`/api/sync/runs` 等接口（带 `ETag / 304` 与 `X-JFFL-Env`），并透明接管 `/data/*` 与 `/atlas/data/*`；
  - 新增 [ecosystem.config.cjs](ecosystem.config.cjs)（`jffl-prod` `:8765` 与 `jffl-dev` `:8766` 双实例隔离库）及 [src/deploy/live.py](src/deploy/live.py)（`python -m src.cli release`：构建 → 入库 → 重载 → 健康验收 → 失败自动回滚），补充离线 ASGI 单测 [tests/test_server.py](tests/test_server.py)。
- [ ] **Phase 1 上线与 EdgeOne 切流**：
  - 管理员账号补齐 `sudo` 权限，填入 `/etc/jffl/env.d/main.env`（`coowner:jffl 640`）ESPN 凭据，并放行防火墙 TCP `80` / `443` / `8080`（隔离 `8765` / `8766` / `5432`）；
  - 合入 PR #27 后在服务器安装 `fastapi` / `uvicorn` 至 `/srv/jffl/.venv`，配置 Nginx 双站（`:80` → `jffl-prod:8765`、`:8080` → `jffl-dev:8766`）并启动 PM2 双实例；
  - 通过 IP 与 `/api/health` 验收 `prod` / `dev` 双站正常后，在 EdgeOne 控制台切换域名源站至腾讯云实现无感升级。
- [ ] **Phase 2 本机定时同步迁移**：配置 `jffl` 服务账号的 `cron` / `systemd timer` 执行 6 检查点同步 + `db ingest` + 长图构建，稳定运行后暂停 GitHub Actions `Sync ESPN Data`。
- [ ] **Phase 2 服务器安全与内存瘦身**：确认全员 SSH 公钥免密稳定后关闭 `PermitRootLogin` 与 `PasswordAuthentication`；确认无依赖后停用闲置 PostgreSQL 服务。
- [ ] **Phase 2 通知与可选自动发版**：新增 `src/common/notify.py` 接入企业微信 / 飞书群机器人推送同步与告警结果（读取 `sync_runs`）；按需新增 `push prod` SSH 自动触发 `src.cli release` 工作流。
- [ ] **后续功能规划**：D/ST 范特西专项图鉴、周报阵容点击直达球员图鉴、跨赛季切换（待 2027 新赛季开始后接入）。
