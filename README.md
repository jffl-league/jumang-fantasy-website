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
│   ├── favicon.ico / manifest.json / sw.js / pwa.js  多端网站图标与 PWA 安装/缓存入口
│   ├── *.js / *.css             前端逻辑与样式
│   ├── assets/                  Logo、多尺寸图标（icons/）、队标、手册 PDF、二维码
│   ├── data/                    已生成的联盟数据（站点直接读取）
│   │   ├── league.json          联盟快照：球队、阵容、积分、赛果、预计分与 ESPN 实时胜率
│   │   ├── pbp-snapshot.json    逐档胜率曲线、赛段横轴时间窗与关键事件
│   │   ├── pbp-manifest.json    快照哈希门禁
│   │   ├── friend-report.json   红黑榜
│   │   ├── bye-weeks.json       轮空周配置
│   │   └── sync-status.json     可选只读同步健康状态快照（由 --write-status 生成）
│   ├── build-long.cjs           周报长图增量构建入口
│   ├── longreport.cjs           长图 DOM 渲染模板
│   └── 周报长图.png             成品长图
├── config/                      集中业务配置（双层规则体系）
│   ├── rules/common.json        全盟共同默认规则（检查点、槽位、计分、平分、席位阈值、部署目标）
│   ├── leagues/elite.json       精英盟差异覆写与路径配置
│   └── league.json              联盟索引与向后兼容入口
├── src/                         按单一职责拆分的 Python 核心模块
│   ├── cli.py                   统一命令行入口（python -m src.cli <init|fetch|build|odds|pbp|check|pack|deploy|sync|logs>）
│   ├── sync.py                  全流程串联编排（fetch → build → pbp → long → deploy）
│   ├── common/                  共享常量、配置/.env、原子 IO、脱敏协议、诊断摘要与结构化日志
│   ├── espn/                    ESPN 抓取、检查点窗口、凭据体检与归档
│   ├── league/                  league.json 冷启动初始化与构建、身份/阵容/比分/战报重建、比分对账与放行 CLI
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

### 1.1 核心能力与工程保障

- **跨平台去硬编码与凭据隔离**：全面兼容 Linux、macOS 与 Windows 路径及 Chrome / Chromium 自动探测；进程环境变量优先级高于 `.env`，零凭据打印、落盘或入库。
- **多端图标与 PWA 安装入口**：基于品牌深底生成 `favicon.ico`、`favicon-32x32.png`、`apple-touch-icon.png` 及 PWA 192/512/maskable 图标；提供 `manifest.json`、`sw.js`（数据 Network-First、静态资源 SWR）与 `pwa.js`，在 `<head>` 提前捕获 `beforeinstallprompt` 避免脚本竞态，并在顶部工具栏皮肤切换按钮左侧提供全端安装入口（桌面/Android Chrome & Edge 原生一键弹窗与手动兜底指引、iOS Safari、iOS Chrome 及 macOS Safari 添加到程序坞指引），已安装或独立模式启动时自动隐藏。
- **配置集中与统一流水线**：`config/league.json` 集中维护联盟参数、6 检查点与 EdgeOne 部署目标（`jumang-fantasy-football-league` / `jumangfantasyfootball.cn` / `chinese-mainland`）；`src/cli.py` + `src/sync.py` 串联全流程，`src/deploy/edgeone.py` 复用 `pack.py` 白名单与凭据防泄露门禁实现一键部署（保留 zip 打包兜底）。
- **数据质量与图表同步**：同周同步自动刷新 ESPN 实时胜率（含数值未变不刷时间戳的 `NO_CHANGE` 幂等保护与 `hold` 冻结保护）并在 diff 报告呈现；`pbp_export.py` 导出赛段横轴时间窗，`pbp-chart.js` 自动渲染并在缺窗时重算补齐；全面兼容 W15–W17 季后赛（自动填充 `playoffs.officialMatchups` 与 `playoffs.consolationMatchups`，通过 `config/league.json` 的 `lockedPlayoffSeeds` 锁定常规赛最终种子以防季后赛 BYE 调整污染排位，配套 `#8` 首轮轮空阶梯式相邻排位/保级赛程树 `consolation-ladder.js`——严格按无序精确队对匹配 ESPN 赛果、未匹配场次暂不更新并自动推演后续轮次，以及轮空单侧对局与可变场次校验）；nflverse 拉取支持 `GITHUB_TOKEN` + Releases 直链 + 本地缓存三层兜底。
- **日志与可观测性**：`logs/sync-history.jsonl` 滚动日志（保留最近 50 条）、全字段递归凭据脱敏、阶段耗时与调度漂移统计（`scheduleDriftMin`）、GitHub Actions Step Summary 诊断面板，以及只读健康快照 `preview-fusion/data/sync-status.json`（保留最近 20 条，页面页脚自动读取展示最近 5 条云端同步健康状态）。
- **离线回归与提交前门禁**：`npm run check:all` 一键覆盖 Ruff、Pyright、ESLint、Prettier、`tsc --noEmit`（`NodeNext`）、Python/前端离线单测、`release_check.py --self-test` 与 `build-long.cjs --dry-run`。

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
   - GitHub `schedule` 仅在默认分支（`prod`）生效，且免费队列高峰期可能严重延迟或丢点（云端 `schedule` 触发已自动附带 `--allow-delayed`，即使迟到超过 3 小时也会回溯至最近检查点完成同步，不再静默空跑）；在 **Actions → Sync ESPN & Deploy EdgeOne → Run workflow** 可随时选 `dev` 或 `prod` 分支手动触发（在 `dev` 测试推荐勾选 `dry_run=true`，或将 `deploy_env` 设为 `preview` 验证 EdgeOne 预览环境，且仅 `prod` + `production` 会回写仓库）。
   - **准点触发方案**：推荐使用 **腾讯云 SCF 云函数定时触发**（选中国香港或新加坡地域，按 6 检查点北京时间调用 GitHub `workflow_dispatch` API），与仓库内置 `schedule` 形成双保险（亦可选 cron-job.org 等外部定时服务）。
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

## 6. 待办事项

### 6.1 多盟架构重构计划（双层规则抽离 + 主干参数化）

为在**同一静态站点**支持精英盟、新人盟及未来更多橄榄球范特西联盟，同时保持现有生产链路与 8 项精英盟基线数据零回归，项目确立三阶段演进路线与双层规则抽离方案：

- **三阶段总体演进**：
  1. **阶段 1 · 多盟重构与双盟上线**（纯静态 + 定时 CI，零常驻服务器成本）→
  2. **阶段 2 · 年度球员图鉴 Player Atlas**（赛季末 DuckDB 离线构建 + 静态 JSON 冻结，复用阶段 1 计分规则快照）→
  3. **阶段 3 · 联盟插槽化与多用户登录**（按需验证与异步构建、Auth + 数据库 + Cookie 安全托管，届时引入有计算能力的后端）。
- **双层联盟规则抽离**：
  - **全盟共同规则层** `config/rules/common.json`：沉淀默认数据源（`provider: "espn"`）、6 检查点时间表、首发槽位与排序模板（`rosterSlots`）、计分映射与容差（`scoring`）、默认平分与概率模型参数（`tiebreakers`）、席位展示阈值（`seatThresholds`）及红黑榜时序守卫。
  - **单盟差异覆写层** `config/leagues/<slug>.json`：仅声明各盟独有参数（`leagueId`、队数、分区数、常规赛周数、季后赛人数与对阵模板、是否启用保级规则及降级名额、`lockedPlayoffSeeds`、品牌标题/Logo 与数据目录）。
  - **运行期合并**：由 `src/common/config.py` 对两层配置执行 `deep_merge` 生成 `effectiveRules`，供 Python 同步/建模引擎与前端渲染层统一读取；兼容保留原有 `config/league.json` 读取入口。

#### 重构里程碑（单任务闭环，均在 `dev` 分支推进，每步通过 `npm run check:all` 后提交）

- [x] **M1：双层规则抽离与后端参数化底座**
  - **目标与改动**：建立 `config/rules/common.json` + `config/leagues/elite.json`；在 `src/common/config.py` 实现 `deep_merge` 与 `LeagueContext`；清除 `src/espn/cli.py`、`src/espn/credentials.py`、`src/espn/archive.py`、`src/models/odds.py` 模块导入期的 `_CFG` 全局冻结；CLI（`fetch` / `build` / `odds` / `pbp` / `check` / `sync`）全链路支持 `--league <slug>`；按盟隔离 `espn_raw/` 与 `data/<slug>/`（精英盟保留兼容路径），全盟共享 `_pbp_cache/` 与 `bye-weeks.json`；解除 `src/pbp/pbp_export.py` 第 1778 行 `16 队 / 8 场` 写死断言并改由规则驱动；顺手修复 `src/league/friend_report.py` 第 56 行 `slot >= 20` 误排除 `FLEX (23)` 的缺陷；吸收协作者已验证的 `odds.py` 分区/席位参数化与 `apply_league_format`。
  - **验收门禁**：不传 `--league` 时与当前行为 100% 一致；精英盟 8 个生产 JSON 的 SHA-256 零变化；`npm run check:all` 全项通过。

- [x] **M2：冷启动初始化与权威构建引擎**
  - **目标与改动**：新增 `python -m src.cli init --league <slug>` 冷启动子命令，直接从 ESPN `mSettings` / `mTeam` / `mSchedule` 生成初始 `league.json` 与骨架，彻底消灭从精英盟复制“脏基线”导致的身份/阵容/比分污染；将协作者验证过的球队身份（`identity`）、纯净阵容（`roster_identity`）、真实对局比分（`matchup_identity`）及战报第 1/2/4 节重建（`report_full`）沉淀为标准构建能力，严格保留第 3 节红黑榜赛前 `SKIP` / 赛后重算时序红线；合入对局详情页“客队左、主队右”修复与前端回归单测。
  - **验收门禁**：使用新人盟已归档 raw payload 离线冷启动验证，占位名称与旧头像计数为 0；红黑榜无实战分严格 `SKIP`；新增 Python/JS 离线单测全部通过。

- [x] **M3：前端规则驱动与赛制模板适配**
  - **目标与改动**：解除 `preview-fusion/app.js` 第 499 行 `teams.length !== 16` 写死限制；将 `slotDuel()` 槽位顺序、`seat-status.js` 席位与保级阈值及球员中文统计项映射收口为读取 `effectiveRules`；改造 `playoffs.js`、`consolation-ladder.js`、`seat-status.js` 按赛制与规则开关自动适配单分区（隐藏分区排名 Tab）、无保级制度（隐藏保级区标签与 `#8–#16` 保级天梯）以及不同常规赛周数/季后赛人数模板。
  - **验收门禁**：精英盟界面与渲染结果无任何退化；模拟单分区/无保级/非 16 队规则配置时前端无报错且 UI 区块正确显隐。

- [x] **M4：单站多盟切换器与按盟周报长图**
  - **目标与改动**：在单一 `preview-fusion/` 主干（不再复制多份前端目录）引入 `data/leagues.json` 清单与顶部联盟切换器（支持 `?league=<slug>` URL 直达与浏览器按盟独立缓存）；统一 `app.js`、`pbp-chart.js`、`weekly-report.js`、`fusion.js`、`dual-sync.js` 路径解析，切换盟时联动切换对局、积分榜、PBP 胜率曲线、红黑榜、页头品牌/ESPN 链接、同步健康状态与周报长图下载；改造 `preview-fusion/build-long.cjs` 与 `longreport.cjs` 支持 `--league=<slug>` 增量生成与沙箱安全渲染（`pipe: true` + `/tmp/` profile）。
  - **验收门禁**：双盟来回切换时 PBP 与长图不串数据，非数据区 DOM 与双皮肤保持一致；`build-long.cjs --dry-run` 与新增前端切换测试通过。

- [x] **M5：新人盟真实数据接入与 CI/CD 多盟编排**
  - **目标与改动**：新增 `config/leagues/rookie.json`（`leagueId=474092901`、单分区、15 周常规赛、7 队季后赛、无保级），完成新人盟冷启动初始化与全链路同步；更新 [.github/workflows/sync-and-deploy.yml](.github/workflows/sync-and-deploy.yml) 按配置清单批量同步所有盟（共享 `_pbp_cache/`）后单次打包部署至同一 EdgeOne 站点；更新 `src/deploy/pack.py` 白名单与防泄露校验覆盖多盟子目录。
  - **验收门禁**：`dev` 分支与 EdgeOne `preview` 环境双盟同步及展示验证通过，精英盟 8 个 JSON 零异常，再经 `dev → prod` PR 合入生产。

---

### 6.2 仓库维护待办

- [ ] **Task 7：清理根目录 6 个兼容薄壳**：待腾讯云 SCF 定时触发首次跑通上线且确认停用老 Windows / WorkBuddy 定时任务后，删除根目录 `fetch_espn_auto.py`、`build_league_from_raw.py`、`odds_model.py`、`pbp_refresh.py`、`release_check.py`、`_pack_deploy.py`，将 `package.json` 门禁脚本与离线单测切换至 `src.*` 统一入口，实现根目录零散 `.py` 归零。
