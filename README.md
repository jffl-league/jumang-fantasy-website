# 巨蟒橄榄球范特西联盟 · 周报站与数据链路

JFFL（巨蟒橄榄球范特西联盟）周报静态站及 ESPN / NFLverse 数据同步链路。本项目为**独立非官方**的范特西竞技社群项目，与 National Football League (NFL)、ESPN 及 nflverse 项目无任何隶属、授权、赞助或背书关系。

---

## 1. 项目结构

```
JFFL-Fantasy-Web/
├── .github/workflows/           GitHub Actions 质量门禁
│   └── ci.yml                   PR / 分支门禁 CI（运行 npm run check:all）
├── preview-fusion/              静态站源码（经 Vite 构建至 dist/ 发布）
│   ├── index.html               主页面入口（双皮肤：荣耀版 / 经典版）
│   ├── entries/                 Vite MPA ESM 入口（main.js / atlas.js / intel.js / ops.js）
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
│   ├── intel/                   AI 个人情报包生成器多页前端（index.html / intel.css / scoring-compact.js / compiler.js / app.js）
│   ├── scoring/                 只读计分规则查看器、统一规则源与计分种子导出（archive.js 离线归档 / store.js 数据库按需加载与缓存 / viewer.js + viewer.css 弹窗 / seed.js 种子生成与下载 / seed-dictionary.json + seed-map.json 种子字典与映射）
│   ├── userscripts/             站点静态托管的油猴脚本（jffl-scoring.user.js，当前 V0.6.5，随 Vite 构建复制到 dist/userscripts/）
│   ├── ops/                     隐藏只读运维监控面板（index.html / ops.css / format.js / app.js，需 JFFL_OPS_TOKEN）
│   ├── build-long.cjs           周报长图增量构建入口（支持 --league=<slug>）
│   ├── longreport.cjs           长图 DOM 渲染模板
│   └── 周报长图.png             精英盟成品长图
├── config/                      集中业务配置（双层规则体系）
│   ├── rules/common.json        全盟共同默认规则（检查点、槽位、计分、平分、席位阈值、部署目标）
│   ├── leagues/                 单盟差异覆写配置（elite.json / rookie.json / salarycap.json）
│   └── league.json              联盟索引与向后兼容入口
├── src/                         按单一职责拆分的 Python 核心模块
│   ├── cli.py                   统一命令行入口（python -m src.cli <discover|add-league|bootstrap|init|fetch|build|odds|pbp|atlas|db|serve|release|check|pack|deploy|sync|logs>）
│   ├── sync.py                  全流程串联编排（fetch → build → pbp → long → deploy）
│   ├── common/                  共享常量、配置/三级凭据加载、原子 IO、脱敏协议、诊断摘要与结构化日志
│   ├── espn/                    ESPN 抓取、检查点窗口、凭据体检与归档
│   ├── league/                  league.json 初始化与构建（builder / format_rules / matchups / identity / roster / reconcile）
│   ├── models/                  季后赛概率与种子枚举模型（standings / clinch / odds）
│   ├── scoring/                 多盟 JFFL 计分规则解析、scoring.json 导出与纯函数计分器
│   ├── pbp/                     nflverse parquet 缓存、基线重建、抽取/文案/模拟评估器与 PBP 导出
│   ├── atlas/                   球员数据图鉴管道（inspect 体检 / ratings 7 档评级 / positions / aggregators / builder / scoring_keys_2026.json 已审核 69 项计分键清单，仅校验不作兜底）
│   ├── db/                      SQLite 3 (WAL) 存储层、6 表 schema 与工作区幂等导入器（ingest / status）
│   ├── server/                  FastAPI 后端服务、ETag/304 缓存、只读运维接口（ops.py）与 /data/*、/atlas/data/* 透明托管
│   └── deploy/                  EdgeOne 部署、zip 打包、凭据防泄露校验与 .live-release 回滚发布器（live.py）
├── tests/                       离线单元测试与回归套件（Python unittest + Node test）
├── data/                        运行时 SQLite 数据库（prod.db / dev.db，不入库）
├── espn_raw/                    ESPN 原始响应存档（最近一次）
├── dist/                        Vite MPA 生产构建产物（bundles/ 哈希资源 + 运行时数据，不入库）
├── ecosystem.config.cjs         PM2 双环境隔离配置（jffl-prod :8765 与 jffl-dev :8766）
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

- **跨平台去硬编码与三级凭据隔离**：全面兼容 Linux、macOS 与 Windows 路径及 Chrome / Chromium 自动探测；`src/common/config.py` 按 **`进程环境变量 > /etc/jffl/env.d/*.env（支持 JFFL_ENV_DIR 覆盖，按文件名字典序）> 项目根目录 .env`** 注入凭据（目录缺失或无权限时静默跳过，模板空值占位不阻断回退），零凭据打印、落盘或入库。
- **Vite MPA 构建与前端性能优化**：通过 `vite.config.mjs` 产出多页 `dist/` 与 `bundles/` 内容哈希强缓存资源（保留 `preview-fusion/` 源码与 `build-long.cjs` 本地直跑兼容），`sw.js` 升级 `jffl-pwa-v2`（`bundles/` Cache-First、`/atlas/data/` SWR、`/data/` Network-First）；移除无效串行 API 探测并恢复 `no-cache` 条件缓存，PBP 快照改为空闲后台加载与 `rAF`/二分查找交互优化，搜索防抖与模块拆分（`standings.js` / `match-detail.js` / `pbp-legacy.js` / `pbp-svg.js`）；多页共享导航（`shared/site-nav.js`）将首页 4 个锚点（赛周总览 / 本周对阵 / 球队排名 / 关于联盟）收口为「周报首页 ▾」Hover 下拉菜单（桌面端悬停与键盘焦点展开，触屏端点击展开/收起，双皮肤同步适配）。
- **多盟 JFFL 计分引擎与球员数据图鉴**：`src/scoring/` 独立解析 ESPN `scoringItems` 并提供多盟纯函数计分器；`src/pbp/nflverse.py` 支持 6 表扩展（复用单 HTTP 会话）、404 优雅降级（离线时透传 `missingStatus`）与 `sha256` 透传；`src/atlas/`（含 DuckDB 聚合、输入指纹 `inputsSha256` 增量跳过与 7 档 `E–S+` 分位评级，IDP 位置归一化优先依据 `players.parquet` 的 `ngs_position` / `depth_chart_position` 将 `EDGE` / `INTERIOR_LINE` 纠偏至 `DL` 并将 `rawPosition` 同步标为 `EDGE` / `DT` 以适配工资帽 `DE`/`DT` 子筛选，避免 3-4 外线冲传手被误判为 `LB`）已接入 `sync --all-leagues` 主流程（**主站优先非阻塞容错**：图鉴异常仅记 `ATLAS_WARN`，绝不阻断主站同步、部署或入库，且不透传 `--force`）；`preview-fusion/atlas/` 实现三盟动态计分重算、双八维雷达图、动态赛季/降级状态横幅与 QB/RB/WR/TE/DL/LB/DB/K 专属交互面板（Python ↔ JS 全集对账误差 `<= 0.02`，附 CC BY 4.0 / CC BY-SA 4.0 / MIT 署名）。
- **SQLite 3 (WAL) 存储层、FastAPI 后端与双环境运维**：架构明确分工——**DuckDB** 负责离线批处理 nflverse Parquet，**SQLite WAL**（`src/db/`）负责线上并发读、历史周次快照留存（`league_snapshots`）、858 球员索引查询（`atlas_players`）与同步运行记录（`sync_runs`）；`src/server/`（FastAPI + `uvicorn`）提供带 `ETag / 304` 与 `X-JFFL-Env` 的 `/api/*` 接口并透明接管 `/data/*` 与 `/atlas/data/*`（前端零改造直连 DB）；内置 `lifespan` 智能自动同步调度器（`src/server/scheduler.py`：`prod` 开启、`dev` 关闭），按 `games.parquet` 真实赛程最后一场开赛后 `+4.0h ~ +4.5h`（常规 TNF/SNF/MNF 夜赛不早于次日 `00:45–01:05 ET`，自动跟随夏/冬令时，贴齐 nflverse `00:30 ET` 定时发包；若非常规赛程如周六赛 12 次退避在次日 `05:20 ET` 前提前耗尽则追加 1 次 `05:20–05:40 ET` 日更兜底）随机抖动优先发 `api.github.com` 轻量探针（限流或异常自动回退直链 `HEAD`，未出则 20–40 分钟随机退避复查（最多 12 次）），确认上游 PBP 更新后再单次拉 ESPN（桌面 Chrome 请求头、盟间 8–20s 随机错峰、`401/403/429` 自动熔断与冷却、`/etc/jffl/sync.paused` 一键静默、子进程互斥锁），并补充美东周二 `03:25–03:50 ET` 翻周收官自动刷新窗口（`--checkpoint F`，6h 内幂等执行，EDT `15:25–15:50` / EST `16:25–16:50 BJT`，对齐 ESPN 美东 `03:00 ET` 翻周结算批次；若同步后仍有联盟 `phase != "closed"` 或遇非熔断临时异常则在 30–45 分钟后自动复查，最多重试 2 次）、美东周四 `05:30–05:55 ET` 官方 Stat Corrections 补跑（仅过去 1–6 天有比赛时触发、独立于凌晨图鉴 `lastStatCorrectionDate` 去重、与开新周重叠时优先执行，含离线非阻断回刷上周 PBP 快照），以及美东周四 `06:05–06:25 ET` 开新周轻量刷新（`--checkpoint A`，EDT `18:05–18:25` / EST `19:05–19:25 BJT`，等待期 `nextCheckAtUtc` 直接指向当日窗口且完成即复位至赛后探针）；凌晨低谷期图鉴预热（`03:10–03:50 BJT`）在休赛期（`[首战-7d, 末战+10d]` 外）自动降频为每周四执行一次，内置本地 `_pbp_cache/` SHA-256 预检与 `prefetch` 后目标比赛日覆盖率门禁（保留并行面板快轨，若上游重打包仍缺当日比赛则跳过注定失败的 PBP 导出并推进 `lastPbpEtag`，避免同 ETag 反复重试），支持运行期热感知外部 `sync-scheduler-state.json` 更新并自动镜像 `prod.db` → `dev.db`（不再回写 GitHub）；针对小内存服务器，长图渲染（`build-long.cjs` / `longreport.cjs`）启用 `sharp.cache(false)` / `sharp.concurrency(1)` 与 Chromium `--disable-dev-shm-usage`，所有子进程调用（`scheduler.py` / `sync.py` / `live.py`）通过 `clean_subprocess_env()` 剥离 PM2 残留的 `NODE_CHANNEL_FD` / `NODE_CHANNEL_SERIALIZATION_MODE` 以防子 Node/npm 进程触发 `SIGABRT (-6)`，非质量守卫类长图异常降级为 `LONG_WARN`（保留 `事件质量守卫` 硬阻断），非熔断 `PARTIAL_FAILED` 且 `changed=true` 时仍会入库已更新赛况并准确记录单盟失败原因与同步完成时间戳；`ecosystem.config.cjs` 与 `src/deploy/live.py` 实现 `jffl-prod`（`:8765`）/ `jffl-dev`（`:8766`）双槽隔离、`git fetch` 3 次短退避重试与失败自动回滚。
- **多端图标与 PWA 安装入口**：基于品牌深底生成 `favicon.ico`、`favicon-32x32.png`、`apple-touch-icon.png` 及 PWA 192/512/maskable 图标；提供 `manifest.json`、`sw.js`（数据 Network-First、静态资源 SWR）与 `pwa.js`，在 `<head>` 提前捕获 `beforeinstallprompt` 避免脚本竞态，并在顶部工具栏皮肤切换按钮左侧提供全端安装入口（桌面/Android Chrome & Edge 原生一键弹窗与手动兜底指引、iOS Safari、iOS Chrome 及 macOS Safari 添加到程序坞指引），已安装或独立模式启动时自动隐藏。
- **双层规则与多盟架构**：通过 `config/rules/common.json`（共同规则）+ `config/leagues/<slug>.json`（单盟覆写，自动单源发现与 `order` 排序、省略冗余 `paths`）经 `src/common/config.py` `deep_merge` 生成 `effectiveRules`；支持 `python -m src.cli discover` 自动探测账号下联盟与赛制兼容性、`add-league --bootstrap` 单命令自动建档并冷启动（`fetch` 冷启动无基线时自动探测当前周次）；后端按盟隔离 `espn_raw/` 与 `data/<slug>/` 并共享 `_pbp_cache/`；前端以单一 `preview-fusion/` 主干驱动规则与赛制自适应（单/多分区、保级开关、槽位映射），通过 `data/leagues.json` 与顶部切换器（支持 `?league=<slug>` 与移动端横向滑动）在精英盟、新人盟与工资帽盟间无缝切换，并支持 `build-long.cjs --league=<slug>` 按盟生成周报长图。
- **只读计分规则查看器与统一 Scoring Store**：首页与球员图鉴共享 `preview-fusion/scoring/viewer.js` 只读弹窗（搜索、分组、移动端适配），展示三盟各 69 项真实配置（公共 2026 模板 `base2026` + 单盟差异覆写，归档与数据库 `207/207` 项一致）；`store.js` 作为赛季总览与图鉴计分重算的共同规则源，按「赛季 + `leagueId` + `slug`」身份校验，旧 39 项索引不会覆盖实时配置；规则默认按需读取 `/api/data/{slug}/scoring`（数据库 API），以页内 Map + `sessionStorage` 缓存（60 秒内免联网、`If-None-Match` + ETag/304 复核、24 小时过期），窗口重新聚焦时主动核验、慢响应先以缓存预览，异常时保留上次验证配置并回退内置归档或兼容 `scoring.json`；附前端离线单测。
- **可信计分规则单一来源（V1.0.3-A.1，旧 39 项默认模板清零）**：彻底移除历史遗留的 39 项 `DEFAULT_JFFL_SCORING_RULES` 常量及其 `default_jffl`、`or dict(...)` 与不可信 `espn_raw` 兜底，图鉴构建只接受**已验证的同盟同季完整 `scoring.json`**（69 项键集合对 `src/atlas/scoring_keys_2026.json` 逐项校验、重复键检测、联盟/赛季身份与有限数值校验）；任一联盟规则缺失或不可信即在写任何产物前以 `ATLAS_FAILED` 终止，绝不用其他默认分值填补。前端 `preview-fusion/atlas/app.js` 在已选联盟规则缺失时禁止静默回退默认盟或第一盟，提示「当前联盟计分规则暂不可用」并保留名单、搜索与切盟能力。已重建 9 个图鉴产物，三盟均由 `scoring.json` 来源 69 项规则生成，与线上数据库/API 索引零差异；附 `tests/test_atlas_scoring_guard.py`、已审核基线夹具与 8 类异常失败演练（缺失 / 坏 JSON / 39 项 / 键替换 / 错季 / 错盟 / 重复键 / 无合法备用）。季节性计分键变更需显式更新 `src/atlas/scoring_keys_2026.json` 并重跑 `atlas build`。
- **冷启动与权威构建引擎**：支持 `python -m src.cli init` / `bootstrap` 直接从 ESPN `mSettings` / `mTeam` / `mSchedule` 冷启动初始化新盟数据，内置球队身份、纯净阵容、真实比分、本地化队标及红黑榜赛前 `SKIP` / 赛后重算时序守卫。
- **配置集中与统一流水线**：`config/league.json` 与 `config/rules/` 集中维护联盟参数、6 检查点与 EdgeOne 部署目标（`jumang-fantasy-football-league` / `jumangfantasyfootball.cn` / `chinese-mainland`）；根目录零散 `.py` 兼容脚本已全面清零，`python -m src.cli` + `src/sync.py` 为唯一全流程 CLI 入口（CI/CD 支持 `--all-leagues` 批量同步后单次打包部署至 EdgeOne），`src/deploy/edgeone.py` 复用 `pack.py` 白名单与凭据防泄露门禁实现一键部署（含 4 次指数退避 `10s / 20s / 40s / 60s`、`check and set region failed` 识别与裸 `Invalid EDGEONE_PAGES_API_TOKEN` 单次复核重试，保留 zip 打包兜底）。
- **数据质量与图表同步**：同周同步自动刷新 ESPN 实时胜率（含数值未变不刷时间戳的 `NO_CHANGE` 幂等保护与 `hold` 冻结保护）并在 diff 报告呈现；`sync` 显式透传 `--checkpoint` 至 `fetch` / `build`，且 `build` / `pbp` 优先匹配目标周 `espn_raw` 防止跨周翻周混读（`ESPN week mismatch`）；`phase="closed"` 判定自动忽略季后赛轮空单侧对局（保持轮空对局自身 `status="progress"` 避免前端误显示为平局）；支持同周手动调整 ESPN 对阵配对、轮空（BYE）切换或季后赛对局重排（`matchups.py` / `reconcile.py` / `builder.py` / `diff.py` 自动按最新对阵重建该场、清理旧对手 `winTrend` 并保留未变场次与重复球队校验）；校准 `slotDuel` / 周报精度舍入、以赛前 `totalProjectedPoints` 为基准的 `projectionChange`、`sync_friend_report` 红黑榜过滤（DNP / 低预计 / 跨赛季块）与 IDP / 轮空归零，修复首发自由球员（`FA` / `proTeamId == 0`）与完赛 DNP 误报并从 `missingBlocks` 排除 `FA`；`pbp_export.py` 导出赛段横轴时间窗，`pbp-chart.js` 自动渲染并在缺窗时重算补齐；全面兼容 W15–W18 季后赛（精英盟 W15–W17 与新人盟 W16–W18 均锁定常规赛最终种子以防季后赛 BYE 调整污染排位，自动填充 `playoffs.officialMatchups` 与 `playoffs.consolationMatchups`，配套 `#8` 首轮轮空阶梯式相邻排位/保级赛程树 `consolation-ladder.js`——按 `regularSeasonWeeks` 动态渲染季后赛周次标签、严格按无序精确队对匹配 ESPN 赛果、未匹配场次暂不更新并自动推演后续轮次，以及轮空单侧对局与可变场次校验）；nflverse 拉取支持 `GITHUB_TOKEN` + Releases 直链 + 本地缓存三层兜底。
- **多盟逐盟即时入库、防假死心跳与 ESPN 超时重试**：`src/db/ingest.py` / `src/cli db ingest` 支持 `--league <slug>`（可重复）与 `--skip-atlas` 选择性入库；`src/cli sync` 支持 `--ingest-db <path>`（已接入 `scripts/ops/sync-now.sh` 与 `src/server/scheduler.py`），在多盟同步中每完成一个联盟即刻写入 `prod.db` / `dev.db`（后续联盟若失败或中断，前面已完成联盟的数据仍已生效）；`src/espn/client.py` 改为 `stream=True` 分块读取，默认连接超时 `15s`、读空闲超时 `25s`、单次请求总硬超时 `60s`（均支持 `JFFL_ESPN_*` 环境变量覆盖），慢连接时实时向 `stderr` 输出 `[PROGRESS]` 字节/速率进度，超时后由 `src/espn/cli.py` 按退避策略最多重试 4 次（仅重试超时/网络中断/`5xx`，`401/403/404/429` 立即熔断不重试）；`default_step_runner`、`src/sync_long.py` 与 `scripts/ops/sync-now.sh`（独立子进程关闭 `fd 9` 防锁占用）统一增加 `[ALIVE HH:MM:SS]` `stderr` 心跳提示，绝不污染 `stdout` 的 `SYNC_RESULT` 协议。
- **日志与可观测性**：`logs/sync-history.jsonl` 滚动日志（保留最近 50 条）、全字段递归凭据脱敏、阶段耗时与调度漂移统计（`scheduleDriftMin`）、GitHub Actions Step Summary 诊断面板，以及只读健康快照 `preview-fusion/data/sync-status.json`（保留最近 20 条，页面页脚自动读取展示最近 5 条云端同步健康状态）。
- **离线回归与提交前门禁**：`npm run check:all` 一键覆盖 Ruff、Pyright、ESLint、Prettier、`tsc --noEmit`（`NodeNext`）、Python/前端离线单测、`python -m src.cli check --self-test --all-leagues` 与 `build-long.cjs --dry-run`。
- **AI 个人情报包生成器（`/intel/`）**：在顶栏「球员图鉴」右侧新增纯前端、零 Cookie 的高密度事实档案 Markdown 生成页（`preview-fusion/intel/` + `entries/intel.js`），复用 `league.json`、`leagues.json`、`scoring`（`ScoringStore`）、`bye-weeks.json` 与 `atlas-index.json`；导出内容**零提示词冗余**，内嵌醒目快照时间戳、Glossary 词典与数据覆盖边界、单行赛制摘要（分区/常规赛周数/季后赛重排/保级名额）、全量 69 项真实计分规则（7 行键值串）、球员 `P25–P90` 上下限区间、本周对阵实得/预计/`Δ` 与 IDP 细位置、积分榜 `PA` 与 `ExpW`；提供**严格互斥**的双模式——模式 A 一键快捷方案（排兵布阵 / 捡人综合推荐，纯数据包）与模式 B 自由模块拼接（必选基座 + 战绩与季后赛概率表 + 独立全盟黑名单 + 含 `D/ST` 32 队差集在内的 9 位置独立 `Top 5 / 10 / 20 / ALL` 深度及「⚡ 满血 ALL」），主推 `.md` 附件下载并在超 8 KB 时自动预警。
- **隐藏只读运维监控面板（`/ops/`）**：新增独立多页路径 `/ops/`（`noindex,nofollow`，不在前台主导航或页脚暴露入口）与 `/api/ops/overview`、`/api/ops/logs` 两个只读接口（`src/server/ops.py`）；通过 `JFFL_OPS_TOKEN` 环境变量鉴权（仅接受请求头 `Authorization: Bearer` 或 `X-JFFL-Ops-Token`，未配置时 fail-closed 返回 `503`，响应强制 `Cache-Control: no-store` 且 SW 旁路），实时聚合自动调度器状态与探针倒计时（`scheduler.py` 读写锁与运行锁解耦，探测/同步期间 `/api/health` 与 `/api/ops/overview` 无阻塞即时返回 `probing` / `syncing` 阶段）、门禁页支持 15s 超时保护与全量异常提示、多盟与图鉴新鲜度 / PBP 缓存、内嵌 `/api/health` 实时探针与可复制原始 JSON 快照、合并同步历史（DB + JSONL）与脱敏后的 `auto-sync.log` 检索查看器。

---

## 2. 快速开始

### 2.1 仅预览网页或启动本地后端（无需密钥）

```bash
# 方式 A：纯静态预览（直接读取 preview-fusion/data/）
python3 -m http.server 8765 --bind 127.0.0.1 --directory preview-fusion
# 或使用 npm script：npm run preview

# 方式 B：本地 FastAPI + SQLite (WAL) 后端托管（推荐）
npm run build:web
.venv/bin/python -m src.cli db ingest --root .
.venv/bin/python -m src.cli db status --root .
.venv/bin/python -m src.cli serve --root . --host 127.0.0.1 --port 8765 --auto-ingest
.venv/bin/python -m src.cli release --dry-run
# 浏览器打开 http://127.0.0.1:8765/ 与 http://127.0.0.1:8765/api/health
```

站点数据直接来源于 `preview-fusion/data/` 或导入后的 `data/jffl.db`，无需联网或凭据。

### 2.2 同步最新 ESPN 数据（需要凭据）

**凭据**：私有联盟需要两个 Cookie 值（`ESPN_SWID`、`ESPN_S2`；若新人盟使用独立账号，可另配 `ROOKIE_ESPN_SWID`、`ROOKIE_ESPN_S2`）；若使用腾讯云 EdgeOne Makers 一键部署，还需 `EDGEONE_API_TOKEN`。`python -m src.cli` 按 **`进程环境变量 > /etc/jffl/env.d/*.env（支持 JFFL_ENV_DIR 覆盖）> 项目根目录 .env`** 三级优先级读取（复制 `.env.example` 修改），不会打印、写入或缓存这些值。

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

### 2.4 GitHub Actions 质量门禁

仓库已全面迁往腾讯云自托管服务器（数据同步与发布由 `scheduler.py` 及 `scripts/ops/` 接管），旧云端同步与 EdgeOne 部署工作流（`sync-data.yml`、`deploy-site.yml`、`sync-and-deploy.yml`）已移除，目前仅保留：

- [ci.yml](.github/workflows/ci.yml)：在 `dev` / `prod` 的 `push` 与 `pull_request` 上运行 `npm run check:all` 质量门禁。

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

### 5.2 服务器日常发版与运维手册

服务器运维入口统一收口在 `scripts/ops/`（相对定位，支持 `JFFL_ROOT`、`JFFL_USER`、`JFFL_PYTHON` 环境变量覆盖），日常只需记住以下 4 条命令：

| 脚本 | 执行命令 | 作用 |
| --- | --- | --- |
| [deploy-dev.sh](scripts/ops/deploy-dev.sh) | `sudo bash /srv/jffl/scripts/ops/deploy-dev.sh` | 拉取 `origin/dev` → 构建 `dist/` → 热重载 `jffl-dev`（`:8080`）→ 健康检查（失败自动回滚）→ 从 `.live-release` 镜像最新数据到 `dev.db` |
| [deploy-prod.sh](scripts/ops/deploy-prod.sh) | `sudo bash /srv/jffl/scripts/ops/deploy-prod.sh` | 拉取 `origin/prod` 到 `.live-release` → 构建 `dist/` → 热重载 `jffl-prod`（`:80`）→ 健康检查（失败自动回滚） |
| [sync-now.sh](scripts/ops/sync-now.sh) | `sudo bash /srv/jffl/scripts/ops/sync-now.sh` | 手动触发一次全盟限速同步（`flock` 防并发、盟间智能错峰、`401/403/429` 熔断、先 `--skip-long` 入库再通过 `src.sync_long` 后置渲染长图、免 `build:web`，并同步刷新 `sync-scheduler-state.json` 供调度器热感知） |
| [status.sh](scripts/ops/status.sh) | `bash /srv/jffl/scripts/ops/status.sh` | 只读总览：双环境 Git 版本、`/api/health`（含自动调度器计划时间）、双库 `db status`、`_pbp_cache/` 与熔断开关状态 |

**代码与数据分离保障**：

- 发版默认**保护**运行时 `preview-fusion/data/`（最新赛况 JSON 与子盟长图）、`preview-fusion/atlas/data/`（最新球员图鉴分片与索引）及根级 `preview-fusion/周报长图.png`、`preview-fusion/build-info.json`，在 `git reset --hard` 前后自动备份与恢复；若需强制放弃本地数据可显式传 `--no-preserve-data`。
- 发布、同步与 nflverse 拉取均通过 `stderr` 实时输出阶段进度、耗时与下载速率（不污染 `stdout` 协议 JSON），`git fetch` 与 Parquet 拉取内置瞬时网络重试，并支持 `JFFL_PBP_CACHE_DIR` 环境变量共享缓存目录。
- nflverse 大文件（`>= 2 MiB` 且支持 `Accept-Ranges: bytes`）默认启用 4 路并发 `Range` 分片下载与单分片独立重试（可用 `JFFL_NFLVERSE_RANGE_WORKERS` 调整，`1` 关闭），并支持可选公开镜像前缀 `JFFL_NFLVERSE_MIRROR`（不携带凭据、强制校验 API `sha256`、异常无缝回退 GitHub 直链）。
- 多盟同步（`sync --all-leagues`）会前置执行一次共享 nflverse Parquet 缓存同步（`pbp --sync-cache-only --tables atlas|core`），下游各盟 `pbp` 与 `atlas build` 统一复用 `--offline` 本地缓存；直链回退内置 `_pbp_cache/.nflverse-meta.json`（`HEAD`/`If-None-Match` ETag 短路、会话级 403 直链快路径、可选表 12h 404 冷却），避免重复探测与重复下载。
- `sync-now.sh` 与后台调度器默认传 `--ignore-window`（仅跳过 ESPN 抓取时间窗，保留下游 `pbp` 与长图 `NO_CHANGE` 零开销跳过）；自动调度按四轨分工运行：
  1. **开新周面板快轨（周四 A）**：美东周四 `06:05–06:25 ET`（EDT `18:05–18:25` / EST `19:05–19:25 BJT`），仅跑 `fetch + build`（`--skip-pbp --skip-long --skip-atlas`），不再在赛前白等 nflverse 下载。
  2. **比赛日 / 收官并行主轨（线 1+2）**：赛后首探按末场开赛后 `+4.0h ~ +4.5h` 触发（常规 TNF/SNF/MNF 夜赛不早于次日 `00:45–01:05 ET`，自动跟随夏/冬令时）；若周六等非常规赛程 12 次退避在次日 `05:20 ET` 前提前耗尽则追加 1 次 `05:20–05:40 ET` 日更兜底。周二翻周收官改按美东 `03:25–03:50 ET` 锚定（EDT `15:25–15:50` / EST `16:25–16:50 BJT`，对齐 ESPN 美东 `03:00 ET` 翻周结算批次；若同步后仍有联盟 `phase != "closed"` 或遇非熔断临时异常则在 30–45 分钟后自动复查，最多重试 2 次）。后台并行启动 `pbp --sync-cache-only --tables core`（仅拉 `pbp/games/players`），主线先跑 ESPN 面板并立即第一次入库 SQLite；待 `core` 就绪后调用 `src.sync_pbp` 刷新多盟胜率波动图并立即第二次入库。比赛日同步结束后会通过 `check_gameday_pbp_coverage()` 核验 `play_by_play` 是否已真实覆盖当日 `game_id`（避免周中旧周勘误包 ETag 假阳性或 `BUSY_LOCKED` 误推进 `lastSyncedGameday`，未覆盖则记录新 ETag 并继续退避轮询）。
  3. **长图后置轨（线 3）**：核心数据入库后由 `src.sync_long` 后置渲染多盟周报长图，彻底移除数据同步链路的 `npm run build:web`。
  4. **低谷期图鉴与缓存预热轨（线 4）+ 周四 Stat Corrections 补跑**：常规每日 `03:10–03:50 BJT` 随机抖动窗口由 `src.sync_atlas` 独立拉取全部 `atlas` Parquet 并执行 `atlas build` 与增量入库（不触碰 ESPN Cookie，绝不抢占已到点的比赛日同步；休赛期 `[首战-7d, 末战+10d]` 外自动降频为仅周四执行一次）。此外在美东周四 `05:30–05:55 ET`（EDT `17:30–17:55` / EST `18:30–18:55 BJT`，仅当过去 1–6 天有比赛时）额外补跑一次 `run_offpeak_atlas_pipeline(..., refresh_pbp=True)`，独立用 `lastStatCorrectionDate` 去重并严格先于周四 `06:05 ET` 开新周，吸收官方周三夜→周四晨 Stat Corrections 终稿（图鉴 + 离线非阻断回刷上周 PBP 快照）。
- ESPN 抓取默认使用紧凑视图（`mBoxscore + mMatchupScore + kona_player_info`）并回填公开 NFL 伤病状态表，将单盟传输体积由 ~1.9 MB（解压 ~9.9 MB）压缩至 ~0.3 MB（解压 ~1.8 MB），异常或缺队时自动回退旧 `mRoster`；多盟单轮同步通过临时 `--shared-public-file` 复用公开赛程与伤病表，并按前一盟 fetch 后真实耗时智能扣减盟间错峰等待。
- `atlas build` 在全表 `pyarrow` 扫描前先基于本地缓存 `sha256` 与计分规则做快速指纹短路（离线/在线指纹归一）；`db ingest` 基于文档 `sha256` 与图鉴分片联合哈希 `atlas_bundle_sha:<season>` 跳过未变更文档和 1,000+ 球员全量 `UPSERT`。
- FastAPI 服务侧所有只读 API 与 `/data/*`、`/atlas/data/*` 路由均使用 `JfflStore(readonly=True)`（`PRAGMA query_only=ON`，零建表/写锁争用）；挂载 `GZipMiddleware`（`>=1 KB` 自动压缩）；`/build-info.json`、`/周报长图.png` 及 `/data/{slug}/` 静态产物回退在托管 `dist/` 时优先直出 `preview-fusion/` 最新运行时文件；图鉴位置分片支持 `atlas_bundle_sha` 秒判 `304` 与零反序列化 JSON 直出；`/assets/` 静态图片默认下发长缓存头（`max-age=86400, stale-while-revalidate=604800`）。
- 前端轻量化：移除遗留的外部 `workbuddy-analytics` CDN 脚本与未使用的 `assets/html-to-image.js`；主站默认盟首屏并行请求 `leagues.json` 与 `league.json` 并改为 `#matches` 事件委托；图鉴检索使用 `WeakMap` 缓存小写索引。
- 发版与 PM2 重启**不会覆盖已存在的 SQLite 数据库**（仅在库文件缺失或显式传 `--ingest` 时入库）；`deploy-dev.sh` 默认从 `.live-release` 镜像最新数据到 `dev.db`，当显式传 `--no-preserve-data` 或 `--ingest` 时会改为从 `dev` 工作树直接入库（便于在合入 `prod` 前验收新图鉴或数据改动）。
- 后台自动调度器会写入滚动日志 `/srv/jffl/logs/auto-sync.log`（单文件 5 MB、最多保留 3 份），可用 `tail -f /srv/jffl/logs/auto-sync.log` 实时查看，`status.sh` 也会自动展示最近 15 行。
- 启用网页版只读监控面板 `/ops/`：在 `/etc/jffl/env.d/main.env`（或本地 `.env`）中配置 `JFFL_OPS_TOKEN=<自定义随机口令>` 并重启服务后，直接访问 `https://<域名>/ops/` 或 `http://<地址>/ops/` 输入口令即可查看（留空时 `/api/ops/*` 默认关闭返回 HTTP 503）。
- 人工一键暂停 / 恢复后台自动同步：
  ```bash
  sudo touch /etc/jffl/sync.paused   # 暂停自动同步（立即生效）
  sudo rm -f /etc/jffl/sync.paused   # 恢复自动同步
  ```

### 5.3 海外出口代理加速与直连故障日志

中国大陆云服务器直连 `lm-api-reads.fantasy.espn.com` 偶发跨境链路极慢或超时；可通过一台海外常驻主机建立反向 SSH 隧道提供本机回环 HTTP/CONNECT 代理。HTTPS 请求经 `CONNECT` 隧道透传，ESPN Cookie 全程端到端 TLS 加密。

- **对比实测参考**：开启 gzip 后，云服务器直连 `lm-api-reads.fantasy.espn.com` 约 `9.1s`（偶发卡死），经海外主机反向隧道约 `1.3s–1.6s`；而 `site.api.espn.com` 直连仅约 `0.24s`。

> **已上线观察中（2026-12-31 现场复盘）**：全站统一网络路由日志、可控隧道重试及日常运维脚本进度/速度/心跳改造方案已实施上线并记录于 [Phase 2.5 网络路由日志、可控隧道重试与运维可观测性改造方案](#phase-25-网络路由日志可控隧道重试与运维可观测性改造方案已上线观察中)。

**1. 出口节点部署（海外常驻主机 + PM2 + SSH 反向隧道）**

在海外常驻主机仓库外目录（如 `~/.local/jffl-proxy/`）通过 PM2 托管两个进程并执行 `pm2 save`：

- `jffl-proxy`：仅监听 `127.0.0.1:18080` 的轻量 HTTP/CONNECT 代理（仅放行 `80/443` 端口、内置回环/私网 IP 拦截防 SSRF、60s 空闲超时、不记录 Cookie / 鉴权头）。
- `jffl-proxy-tunnel`：主动建立反向隧道映射至云服务器回环地址（公网零暴露、断线由 PM2 自动重连，建议配 `restart_delay: 5000` 与 `min_uptime: '10s'`）：
  ```bash
  ssh -N \
    -o BatchMode=yes \
    -o ExitOnForwardFailure=yes \
    -o ServerAliveInterval=15 \
    -o ServerAliveCountMax=3 \
    -o TCPKeepAlive=yes \
    -R 127.0.0.1:18080:127.0.0.1:18080 \
    <server-ssh-alias>
  ```

**2. 云服务器侧启用（二选一）**

- **方案 A（默认推荐）：直连优先 + 超时/卡流切换备用隧道 + 落盘统计**
  仅配置 `JFFL_TUNNEL_PROXY`（兼容旧 `JFFL_ESPN_FALLBACK_PROXY`）：全站默认首轮强制直连（忽略系统代理，硬超时默认 `20s`，可用 `JFFL_NET_DIRECT_TIMEOUT` 调整）；仅在超时 / 断流 / 低速卡流（`JFFL_NET_STALL_TIMEOUT=30` / `JFFL_NET_MIN_SPEED_KBS=8`） / `5xx` 重试时自动切换至备用隧道（`401/403/404/429` 仍立即熔断不切代理），大文件 Parquet 切隧道时自动限并发为 `JFFL_NET_TUNNEL_RANGE_WORKERS=1` 避免拖垮单条 SSH 隧道；并支持 `JFFL_NET_HOST_POLICY` 按域名覆写策略（`direct_first` / `tunnel_first` / `direct_only`）。全站出站路由、耗时、流量与脱敏错误统一写入 `logs/network-route.jsonl`（默认保留最近 7 天 TTL，可用 `JFFL_NETWORK_LOG_TTL_DAYS` 覆盖；启动或查询时自动迁移旧 `logs/espn-network.jsonl`）。

  ```bash
  sudo tee /etc/jffl/env.d/proxy.env >/dev/null <<'EOF'
  JFFL_TUNNEL_PROXY=http://127.0.0.1:18080
  JFFL_NET_DIRECT_TIMEOUT=20
  JFFL_NET_TUNNEL_RANGE_WORKERS=1
  EOF
  sudo chown --reference=/etc/jffl/env.d /etc/jffl/env.d/proxy.env
  sudo chmod 640 /etc/jffl/env.d/proxy.env
  sudo -u jffl -H pm2 restart jffl-prod --update-env
  ```

- **方案 B（备选）：全量环境变量 `HTTPS_PROXY` 零代码代理**
  利用 Python `requests` / `urllib` 原生环境变量支持，无需任何额外参数，所有子进程（`fetch` / `pbp` / `atlas` / `discover` / `avatars` 等）自动生效（`NO_PROXY` 必须保留本机回环与国内域名；若希望全部 ESPN 请求均走代理，可去掉 `site.api.espn.com`）：

  ```bash
  sudo tee /etc/jffl/env.d/proxy.env >/dev/null <<'EOF'
  HTTPS_PROXY=http://127.0.0.1:18080
  HTTP_PROXY=http://127.0.0.1:18080
  NO_PROXY=localhost,127.0.0.1,::1,.cn,.tencentcloudapi.com,.qcloud.com,.edgeone.ai,site.api.espn.com
  EOF
  sudo chown --reference=/etc/jffl/env.d /etc/jffl/env.d/proxy.env
  sudo chmod 640 /etc/jffl/env.d/proxy.env
  sudo -u jffl -H pm2 restart jffl-prod --update-env
  ```

**3. 服务端 `sshd` 心跳保活（推荐）**

避免异常断网后旧连接残留占住 `127.0.0.1:18080`，导致反向隧道无法自动重连：

```bash
sudo tee /etc/ssh/sshd_config.d/99-jffl-keepalive.conf >/dev/null <<'EOF'
ClientAliveInterval 30
ClientAliveCountMax 3
EOF
sudo sshd -t && sudo systemctl reload ssh
```

**4. 连通性验收与直连故障统计**

在云服务器确认监听端口并对比直连与代理耗时：

```bash
ss -tln | grep :18080
curl --compressed --max-time 15 -o /dev/null -sS \
  -w "direct: %{time_total}s HTTP=%{http_code}\n" \
  "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026"
curl --compressed --max-time 20 -x http://127.0.0.1:18080 -o /dev/null -sS \
  -w "proxy:  %{time_total}s HTTP=%{http_code}\n" \
  "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026"
```

启用方案 A 或接入全站网络观测后，可用统一 CLI 查看按域名 / 路由 / 时段聚合的统计（默认读取 `logs/network-route.jsonl`，自动迁移旧 `logs/espn-network.jsonl`）：

```bash
# 按 host × route 查看近 24 小时汇总（含成功率、P50/P95、流量与均速 KB/s）
.venv/bin/python -m src.cli logs --root /srv/jffl/.live-release --network --hours 24 --by-hour

# 查看最近 20 条原始明细
.venv/bin/python -m src.cli logs --root /srv/jffl/.live-release --network --raw --limit 20
```

**5. 随时回退直连**

若需关闭代理，直接删除 `/etc/jffl/env.d/proxy.env` 并重启 `jffl-prod` 即可恢复直连：

```bash
sudo rm -f /etc/jffl/env.d/proxy.env && sudo -u jffl -H pm2 restart jffl-prod --update-env
```

同时可在出口主机按需停用或移除 PM2 进程：

```bash
pm2 stop jffl-proxy jffl-proxy-tunnel
# 若确认不再启用，可彻底移除并保存列表：
# pm2 delete jffl-proxy jffl-proxy-tunnel && pm2 save
```

---

## 6. 待办事项

> 已完成的架构重构（阶段 A）、球员图鉴（阶段 B）及后端底座 / `dev` 上线（阶段 C 已完项）已归档至 [1.1 核心能力与工程保障](#11-核心能力与工程保障)；此处仅保留尚未完成的待办。

### Phase 1 收尾：切流上线

- [ ] **EdgeOne 域名源站切流**：腾讯云双站（`:80` `prod` 与 `:8080` `dev`）已完成公网直连与 W15 数据验收，待浏览器目视确认后在 EdgeOne 控制台切换域名源站至腾讯云实现无感升级。

### Phase 2 运维演进

- [ ] **启用并观察本机智能自动同步**：将 `scheduler.py` + 风控熔断发布至 `prod`（`python -m src.cli release`），实测观察 1 个比赛日的 `nflverse` ETag 探针、子进程同步及 `prod.db` → `dev.db` 镜像运行。
- [ ] **日志轮转与临时文件清理**：为 `pm2-*.log` 配置 `pm2-logrotate`（或系统 `logrotate`）限制体积，定期清理 `/tmp/jffl-*` 历史临时脚本及过期备份目录。
- [ ] **服务器安全与内存瘦身**：确认全员 SSH 公钥免密稳定后关闭 `PermitRootLogin` 与 `PasswordAuthentication`；确认无其他业务依赖后停用闲置 PostgreSQL 服务。
- [ ] **通知与可选自动发版**：新增 `src/common/notify.py` 接入企业微信 / 飞书群机器人推送同步与告警结果（读取 `sync_runs`）；按需新增 `push prod` SSH 自动触发 `src.cli release` 工作流。

### Phase 2.5 网络路由日志、可控隧道重试与运维可观测性改造方案（已上线观察中）

#### 背景与实测依据（2026-12-31 线上排查）

- **网络日志与代理覆盖不完整**：既有 commit `8168cfb` 仅接入了 `src/espn/cli.py` 的 `fetch_league_payload`（`lm-api-reads.fantasy.espn.com`），全站其余 6 处外网请求（`src/pbp/nflverse.py`、`src/espn/client.py` 的 `site.api.espn.com`、`src/espn/credentials.py`、`src/espn/discover.py`、`src/league/avatars.py`、`src/atlas/inspect.py`）均无统一日志与隧道重试追踪；且当未配 `JFFL_ESPN_FALLBACK_PROXY` 而启用全局 `HTTPS_PROXY` 时，既有日志会将路由误标为 `direct`。
- **单隧道队头阻塞实测**：线上历史数据与实时 A/B 测速表明，直连与隧道均随目标域名与时段波动；全局 `HTTPS_PROXY` 将 19 MB `play_by_play` 的 4 并发 Range 分片全量打进单条 SSH 隧道后，外层 TCP 拥塞丢包（吞吐跌至 ~9–15 KB/s）引发严重队头阻塞，连带导致同期经隧道访问 ESPN / GitHub API 全部 20s 超时（同期直连仅 0.8–1.8s）。
- **SSH 运维黑盒**：后台调度（`src/server/scheduler.py` / `src/sync_atlas.py` / `src/sync_pbp.py`）与发版脚本（`src/deploy/live.py`）大量使用 `subprocess.run(..., capture_output=True)` 吞掉子进程 `stderr`，`src/pbp/nflverse.py` 并发分片仅在整块 2 MB 写完后才刷新进度（低速下可达 ~8 分钟零输出），SSH 上机排查时极易误判为进程卡死。

#### 方案模块 A：全站统一出站网络层与路由日志（`src/common/network.py`）

- **统一配置与环境收敛**：云端退出无条件全局 `HTTPS_PROXY`，统一使用 `JFFL_TUNNEL_PROXY=http://127.0.0.1:18080`（向后兼容 `JFFL_ESPN_FALLBACK_PROXY`）、`JFFL_NET_DIRECT_TIMEOUT`（轻量 API 直连硬超时，默认 `15s`–`20s`）、大文件低速/卡流检测阈值（`JFFL_NET_LARGE_MIN_SPEED_KBS` / `JFFL_NET_STALL_TIMEOUT`），以及可选按域名/场景策略（`direct_first` / `tunnel_first` / `direct_only`）；显式检测进程真实代理命中情况，彻底消除 `route` 误报。
- **全站出站接入与单隧道防拥塞**：
  - 覆盖全部出站模块：`src/espn/client.py`（`lm-api-reads` + `site.api.espn.com`）、`src/espn/credentials.py`、`src/espn/discover.py`、`src/pbp/nflverse.py`（`api.github.com` 探针 + Releases / `JFFL_NFLVERSE_MIRROR` 镜像 + Parquet 下载）、`src/league/avatars.py`、`src/atlas/inspect.py`。
  - 默认直连优先，仅在超时 / 断流 / `5xx` / 低速卡流时自动切换隧道重试；`401/403/404/429` 维持立即熔断不切代理重试。
  - 大文件 Parquet 走隧道重试时自动限制并发分片数（如 `workers=1` 或 `2`），防止单条 SSH TCP 隧道被并发大流打满而拖垮轻量 API；并与 `JFFL_NFLVERSE_MIRROR` 镜像路径协同记录完整路由链。
- **全站统一脱敏路由日志（`logs/network-route.jsonl`）**：
  - 滚动保留（如最近 2000 条或按大小轮转），复用 `sanitize_value()` 严格脱敏；每条记录包含 `atBjt` / `atUtc` / `hourBjt`、`module`、`host`、`method`、`purpose`、`configuredMode`、`finalRoute`（`direct` / `tunnel` / `mirror` / `env_proxy`）、`switchedToTunnel`、`attemptCount`、`outcome`、`httpStatus`、`bytes`、`durationSec`、`speedKBps` 以及逐次 `attempts[]` 明细。
  - 新增 `python -m src.cli logs --network [--hours 24] [--host ...]`：按域名 / 时段 / 路由一键输出 `direct vs tunnel vs mirror` 的请求次数、成功率、P50/P95 耗时、平均 KB/s 与切隧道兜底率（兼容旧 `espn-network.jsonl` 查询需求）。

#### 方案模块 B：脚本与后台同步的实时进度、下载速度与心跳可观测性（面向 SSH 日常维护）

- **流式进度粒度升级**：
  - `src/pbp/nflverse.py` 的 `_download_range_chunked` 在 `resp.iter_content(65536)` 读块循环内原子累加已收字节（不再等待整块 2 MB 完成才刷新），每 3–5s 输出瞬时速率、平均速率、完成百分比、ETA、活跃分片数与当前路由（如 `[PBP] play_by_play_2026.parquet [tunnel]: 6.42/19.05 MB (34%) | inst 18 KB/s avg 15 KB/s | ETA 14m | active 4/4`）。
  - `src/espn/client.py` 流式进度行补充当前路由（`direct` / `tunnel`）与尝试次序（`try 1/4`）。
- **统一运行态心跳快照（`data/active-job.json`）与后台日志透传**：
  - 任何同步 / 图鉴 / PBP / 发版任务启动时原子写入 `data/active-job.json`，每 10–15s 刷新 `pid`、`job`、`stage`、`substep`、`route`、`bytesDone`、`bytesTotal`、`speedKBps`、`startedAtUtc`、`updatedAtUtc`（结束时清理或置 `idle`），供 SSH 与 `/ops/` 面板一眼区分“仍在收包”与“真卡死”。
  - `src/server/scheduler.py`、`src/sync_atlas.py`、`src/sync_pbp.py` 将阻塞的 `subprocess.run(..., capture_output=True)` 改造为流式读取子进程 `stderr`，按 30–60s 节流向 `logs/auto-sync.log` 追加 `[HEARTBEAT]`（含当前阶段、已耗时与最新下载/处理摘要），彻底消除 20–80 分钟静默黑盒。
- **日常 SSH 运维脚本升级（`scripts/ops/`）**：
  - `scripts/ops/status.sh`：新增「正在运行的后台任务」区块（解析 `data/active-job.json` + 检查 `logs/sync.lock` 持锁 PID 与已运行时长，超过阈值未刷新自动标 `[STALLED?]`）与「隧道与近 24h 网络路由摘要」区块（检查 `127.0.0.1:18080` 监听与连接数、外层 SSH 隧道 `ss -tin` RTT/重传/速率摘要，并调用 `src.cli logs --network --hours 24`）。
  - `scripts/ops/sync-now.sh`：为 `[1/4]`、`[2/4]` 也补齐 `run_with_heartbeat`（当前仅覆盖 `[3/4]` 与 `[3.5/4]`），心跳行附带最新阶段/速率摘要；`[4/4]` 末尾追加本次同步的网络路由统计（直连/隧道次数、切隧道次数、总下载字节与均速）。
  - `scripts/ops/deploy-prod.sh`、`scripts/ops/deploy-dev.sh`（及 `src/deploy/live.py`）：为 `git fetch`、`npm run build:web`、`db ingest`、`pm2 restart` 各阶段开启流式输出、15s 心跳与分步耗时打印。
  - 新增一键盯盘入口（`scripts/ops/watch-sync.sh` 或 `status.sh --watch`）：合并实时刷新 `active-job.json` + `tail -f logs/auto-sync.log` + 隧道连接状态，便于 SSH 上机直接观测。

#### 方案模块 C：全站时间戳按用户 Locale / 时区本地化

- **痛点现状**：当前前端 `preview-fusion/shared/utils.js` 的 `stamp()`、`preview-fusion/ops/format.js` 的 `formatBjt()`、`preview-fusion/intel/compiler.js` 的 `formatBjtStamp()` 均硬编码 `Asia/Shanghai`，并在 `index.html`、`app.js`、`standings.js`、`match-detail.js`、`match-card.js`、`fusion.js`、`pbp-*.js` 中写死「北京时间 / UTC+8」文案，跨时区成员（如中美多地）查看赛况、同步时间、运维日志与情报包时需手动换算。
- **权威时间源与前端统一封装**：
  - 后端数据文件与 API（`league.json`、`pbp-snapshot.json`、`sync-status.json`、`active-job.json`、`/api/ops/*`、`logs/*.jsonl`）统一以 ISO-8601 UTC（带 `Z` 或明确偏移）作为权威存储字段。
  - 升级 `preview-fusion/shared/utils.js` 提供统一本地化时间工具：`formatLocalStamp(iso, opts)`（基于浏览器 `Intl.DateTimeFormat` 当前 locale 与设备时区自动换算，支持分/秒粒度与显式时区偏移/短标）及 `getLocalTimeZoneLabel()`（动态生成如 `本地时间 · America/Los_Angeles (UTC-8)` / `Asia/Shanghai (UTC+8)`，替代全站硬编码「北京时间」）；可选支持 URL `?tz=` 或本地偏好覆写。
- **全站页面与静态长图边界**：
  - 统一替换首页与弹窗（`index.html`、`app.js` 含检查点预告、`standings.js`、`match-detail.js`、`match-card.js`、`fusion.js`、`dual-sync.js`、`pbp-*.js`）、运维面板（`preview-fusion/ops/format.js` 替换 `formatBjt()`）、球员图鉴/数据中心（`preview-fusion/atlas/`）及 AI 情报包（`preview-fusion/intel/compiler.js` 输出本地时间并显式附时区偏移/UTC）。
  - 静态分享产物 `preview-fusion/longreport.cjs`（无头渲染 PNG）保留显式基准时区（默认 `Asia/Shanghai (UTC+8)` 并清楚标注，支持 `--tz` 覆盖），避免因服务器/CI 容器默认 UTC 导致长图时间漂移。
- **CLI / SSH 运维输出本地化**：
  - `python -m src.cli logs` 与 `scripts/ops/status.sh` 读取 `atUtc` 后默认按当前 shell 的 `TZ` / 本地时区渲染并附时区偏移，兼顾中美协作者 SSH 排查体验。

#### 分步实施计划（次日按单任务闭环推进）

- [x] **Task 1｜全站观测先行（零路由行为变更）**：新增 `src/common/network.py` 统一日志记录器（7 天 TTL、自动迁移旧 `logs/espn-network.jsonl` 并清理）与 `src.cli logs --network` 聚合统计，修正全局代理下 `route` 误报，为全站 6 处出站请求（含 `scheduler.py` 后台探针）接入 `logs/network-route.jsonl` 打点并补齐离线单测。
- [x] **Task 2｜实时进度、下载速度与运维心跳**：改造 `nflverse.py` 实时字节进度（读块累加、瞬时/平均速率、ETA、活跃分片与路由标签）与 `espn/client.py` 路由进度、新增 `src/common/job_status.py` 与 `data/active-job.json` 运行态心跳、打通 `scheduler.py` / `sync_atlas.py` / `sync_pbp.py` / `deploy/live.py` 流式子进程心跳透传，并升级 `scripts/ops/status.sh`（支持 `--watch [秒]` 一键盯盘）、`sync-now.sh`、`deploy-*.sh`。
- [x] **Task 3｜可控隧道重试与线上切换验收**：新增 `src/common/http_tunnel.py` 并在全站 6 处出站接入 `JFFL_TUNNEL_PROXY`（兼容旧 `JFFL_ESPN_FALLBACK_PROXY`）、按域名策略 `JFFL_NET_HOST_POLICY`、低速卡流检测（`30s / 8 KB/s`）与大文件切隧道限并发（默认 `workers=1`）；代码与离线单测已落地，待发版后将线上 `/etc/jffl/env.d/proxy.env` 从全局 `HTTPS_PROXY` 迁至 `JFFL_TUNNEL_PROXY` 并连续观察 2–3 天 `logs/network-route.jsonl` 真实数据。
- [x] **Task 4｜全站时间戳本地化（时区自适应 + 统一格式）**：升级 `preview-fusion/shared/utils.js` 提供统一 `YYYY/MM/DD HH:mm[:ss]` 格式化与动态时区标签（`?tz=` / `localStorage` / 浏览器时区自动换算），替换首页/详情/双轨检查点表/图鉴/`/ops/`（含实时日志与消息内 ISO 时间戳）/`/intel/` 中的硬编码 `Asia/Shanghai` 与「北京时间」文案（保留 `longreport.cjs` 显式基准时区与 `--tz` 覆盖）；新增 `src/common/time_fmt.py` 支持 `src.cli logs`（含 `--auto-sync`）与 `scripts/ops/status.sh` 按 `TZ` / `--tz` 自动转换时间并补齐跨时区（含夏/冬令时）离线单测。

### Phase 3 全仓库定期盘点与代码质量重构（已完成）

- [x] **非 sudo 只读运维体验修复**：让 `src/common/network.py` 的 `load_network_events()` 在无写权限时只读回退解析旧 `espn-network.jsonl`，并给 `scripts/ops/status.sh` 的 `git log` 加上 `-c safe.directory=...`，确保普通用户直接执行 `status.sh` 也能完整展示 Git 版本与网络路由摘要。

- [x] **全盘代码扫描与超大模块拆分**：已拆解 `src/server/scheduler.py`（→ `scheduler_windows.py` / `scheduler_state.py` / `scheduler_pipeline.py` / `scheduler_jobs.py` 及 `run_once()` 分解）、`src/pbp/nflverse.py`（→ `nflverse_cache.py` / `nflverse_download.py`）、`src/players/core_roster.py`（→ `core_roster_policy.py` / `core_roster_events.py`）、`src/players/publish.py`（→ `publish_guard.py`）、`src/players/draft_history.py`（→ `draft_history_audit.py`）、`src/players/registry.py`（→ `registry_audit.py`）、`src/players/draft_supply.py`（→ `draft_supply_core.py`）、`src/atlas/builder.py`（→ `loader.py`）、`preview-fusion/atlas/app.js`（→ `roster-view.js` / `center-bridge.js`）、`preview-fusion/atlas/center-list.js`（→ `center-list-model.js` / `center-list-render.js` / `center-list-weekly.js` / `center-list-compare.js` / `center-list-board.js` / `center-list-views.js` / `center-list-events.js`）、`preview-fusion/atlas/center-views.js`（→ `center-views-fields.js`）、`preview-fusion/atlas/center-weekly.js`（→ `center-weekly-render.js`）、`preview-fusion/atlas/center-recap.js`（→ `center-recap-render.js`）与 `src/server/app.py`（→ `helpers.py` / `routes_api.py` / `routes_compat.py`）。
- [x] **重复逻辑收敛与死代码清理**：统一沉淀 `sha256_bytes` / `sha256_text` / `read_json_dict` / `read_jsonl_dicts` / `write_jsonl_dicts` / `write_json_atomic` 与 `utc_now_iso` / `parse_iso_utc` / `iso_from_epoch_*` 至 `src/common/io.py`、`src/common/time_fmt.py`，并收敛前端 `esc()`、时区偏移、`normalizeText` / `compactText` / `queryTokens` / `formatNumber` / `safeLocalStorage` 至 `preview-fusion/shared/utils.js`（采用非覆盖合并兼容局部 mock）。
- [x] **静态检查、类型系统与单测加固**：修复 macOS 默认 `TMPDIR` 软链导致的 `test_players_*` 假失败，扩展 `jsconfig.json` 覆盖 `preview-fusion/shared/utils.js` 与 `preview-fusion/ops/format.js`，保持 `ruff`、`pyright`、`eslint`、`prettier`、`tsc checkJs` 全项零告警。
- [x] **工程规范与多 Agent 引流体系定型**：以 `AGENTS.md` 为 AI 共同规范唯一主源，各工具专属入口（`CODEBUDDY.md`、`.codebuddy/rules/` 等）仅保留极短引流槽，并通过 `tests/test_repo_hygiene.py` 将根目录零散脚本拦截、规则引流一致性、个人路径扫描与 `.env.example` 密钥留空检查固化为自动化 CI 门禁。
- [x] **重写协作者操作指南（`COLLABORATION.md`）**：替换早期初始化模板，统一承接面向人类协作者的实操手册与 SOP（`dev` / `prod` 分支操作、WorkBuddy / CodeBuddy 等工具选对仓库根目录与新会话验真步骤、PR 描述规范、凭据隔离与发版回滚流程）。

### 产品功能规划

- [ ] **精简对局大盘筛选栏**：移除「本周所有对局推演大盘」下「全部 / 已结束 / 进行中」筛选按钮，减少移动端无用占位。
- [ ] **D/ST 范特西专项图鉴**
- [ ] **周报阵容点击直达球员图鉴**
- [ ] **跨赛季切换**（待 2027 新赛季开始后接入）
