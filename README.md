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

- **方案 A（默认推荐）：直连优先 + 超时切换备用代理 + 落盘统计**
  仅配置 `JFFL_ESPN_FALLBACK_PROXY`：第 1 次尝试强制直连（忽略系统代理，硬超时默认 `20s`，可用 `JFFL_ESPN_DIRECT_TIMEOUT` 调整）；仅在超时 / 断流 / `5xx` 重试时自动切换至备用代理（`401/403/404/429` 仍立即熔断不切代理），并将每次路由、耗时与脱敏错误写入 `logs/espn-network.jsonl`（滚动保留最近 500 条），用于长期分析云服务器直连 ESPN 的异常时段。

  ```bash
  sudo tee /etc/jffl/env.d/proxy.env >/dev/null <<'EOF'
  JFFL_ESPN_FALLBACK_PROXY=http://127.0.0.1:18080
  JFFL_ESPN_DIRECT_TIMEOUT=20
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

启用方案 A 后，可用以下命令查看最近记录及按北京时间小时统计的直连失败率：

```bash
# 查看最近 10 条直连/代理路由日志
tail -n 10 /srv/jffl/.live-release/logs/espn-network.jsonl

# 按北京时间小时统计直连失败次数与代理兜底次数
python3 -c '
import collections, json
path = "/srv/jffl/.live-release/logs/espn-network.jsonl"
stats = collections.defaultdict(lambda: [0, 0, 0])
for line in open(path, encoding="utf-8"):
    r = json.loads(line)
    h = stats[r["hourBjt"]]
    h[0] += 1
    h[1] += int(bool(r.get("directFailed")))
    h[2] += int(bool(r.get("usedFallbackProxy")))
for hour in sorted(stats):
    total, df, fb = stats[hour]
    print(f"{hour:02d}:00 BJT  total={total}  direct_failed={df}  fallback={fb}")
'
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

### 产品功能规划

- [ ] **精简对局大盘筛选栏**：移除「本周所有对局推演大盘」下「全部 / 已结束 / 进行中」筛选按钮，减少移动端无用占位。
- [ ] **D/ST 范特西专项图鉴**
- [ ] **周报阵容点击直达球员图鉴**
- [ ] **跨赛季切换**（待 2027 新赛季开始后接入）

---

## 7. 本次发版变更：计分种子 V1 与油猴脚本 V0.6.5

> 标记：`dev → prod` 待合并（功能已在 Dev 验收）。本节仅列出本次变更的**功能行为、具体修改文件与审核重点**，方便在 GitHub PR 的 Files changed 中逐项核对；不改变既有计分规则、同步链路与生产数据。

### 7.1 功能概览

- **网站下载计分种子**：精英盟 / 新人盟 / 工资帽盟的「联盟计分规则」弹窗新增「下载计分种子」按钮，基于当前已验证的 `scoring.json` 与 `sourceStats` 生成 `JFFL-<slug>-2026.seed.json`（`format: "JFFL-Seed"`、`version: 1`、`dictionaryVersion: "0.2.1"`）。每盟 **157 行**（78 项已确认映射 + 79 项未读取项补停用 0 分），统计为 **74 启用 / 83 停用**，`issues = 0`。
- **来源可信校验**：仅当 `sourceStats` 为非空结构化来源且联盟 / 赛季身份匹配时允许导出；缺失或异常时按钮停用并提示「缺少结构化计分来源」，不输出猜测规则。
- **种子内容校准**：零分项统一输出为停用；`dst.sk/tk`、`idp.sk/tk` 输出 `["1"]` 选项；D/ST 达阵 5 项（`statId 93/101/102/103/104`）同时输出 `misc.*` 与 `dst.*`（启用 6 分）；未读取键全部补停用 0，不再沿用模板默认值。
- **下载油猴脚本与指引**：弹窗内「如何运行种子」四步指引提供 **下载油猴脚本 V0.6.5** 链接，指向站点静态托管的 `/userscripts/jffl-scoring.user.js`（首页 `./` 与图鉴 `/atlas/` 均按相对层级解析，不失效）。
- **后端来源字段与自愈**：`scoring.json` 新增最小结构化 `sourceStats`（仅 `statId / points / pointsOverrides`，不含 Cookie、SWID 或令牌）；`NO_CHANGE` 构建立即幂等刷新旧 `scoring.json`，避免 schema 升级后旧文件永不更新。

### 7.2 具体修改位置（按审核顺序）

| 层 | 文件 | 改动内容 | 审核关注点 |
| --- | --- | --- | --- |
| 后端来源 | `src/scoring/rules.py` | `build_scoring_document()` 输出 `sourceStats`（58 项/盟），仅保留 `statId`、`points`、`pointsOverrides` | 不携带任何凭据或成员信息；原有 69 项规则结构不变 |
| 后端构建 | `src/league/build_cli.py` | `NO_CHANGE` 分支始终调用幂等 `write_league_scoring()`；`BUILT` 时刷新 `leagues.json` 清单；`SYNC_RESULT` 增加 `scoring` 摘要字段 | `--dry-run` 不写盘；内容未变时保持 `NO_CHANGE` 零写入；不影响 `league.json` / 比分数据 |
| 种子生成 | `preview-fusion/scoring/seed.js`（新增） | 种子构建、来源校验、下载（Blob UTF-8）、零分停用、未读取补 0、DST 达阵拆分、状态文案 | 不猜测规则；无结构化来源 fail-closed；仅浏览器本地下载 |
| 种子字典与映射 | `preview-fusion/scoring/seed-dictionary.json`、`seed-map.json`（新增） | 148 键字典（v0.2.1）与映射表 v2（含 `optionsByKey`，仅四项踢球得分输出 `["1"]`） | 不引入旧 39 项默认模板；`rec.rec` 目标为启用 1 分、1 catch |
| 规则存储 | `preview-fusion/scoring/store.js` | `update()` / `profile()` 透传 `sourceStats`；缓存键升级为 `jffl:scoring:v2:` | 旧缓存不会覆盖带来源的新配置；校验身份逻辑不变 |
| 弹窗界面 | `preview-fusion/scoring/viewer.js`、`viewer.css` | 新增「下载计分种子」按钮、状态行、issues 二次确认、「如何运行种子」指引与 V0.6.5 链接；重复 `mount()` 幂等复用并刷新上下文 | 切盟后按钮与链接保持正确；无问题时清除旧告警；窄屏布局正常 |
| 前端入口 | `preview-fusion/entries/main.js`、`preview-fusion/entries/atlas.js` | 引入 `seed.js`，使首页与图鉴弹窗均可导出种子 | 不影响原有页面加载与既有计分规则展示 |
| 脚本托管 | `preview-fusion/userscripts/jffl-scoring.user.js`（新增） | 静态托管油猴脚本 V0.6.5（`@version 0.6.5`，172,876 字节，与原交付文件逐字节一致） | 页面仅提供下载链接，不执行脚本；脚本不代点 ESPN 保存、不读取 Cookie |
| 构建与忽略 | `vite.config.mjs`、`eslint.config.mjs`、`.prettierignore` | Vite 复制 `scoring/` 与 `userscripts/` 到 `dist/`；用户脚本排除在前端 lint / format 之外 | 构建产物 `dist/userscripts/` 与源文件一致 |
| 测试（前端） | `tests/frontend/scoring-seed.test.mjs`、`scoring-seed-match-c1.test.mjs`、`scoring-viewer-mount.test.mjs`、`scoring-store.test.mjs` | 覆盖种子生成与不变量、C.1 回归（157 行 / 74 启用 / `issues=0`）、弹窗挂载与链接路径、来源透传 | 新增用例与既有用例全部离线通过 |
| 测试（后端） | `tests/test_scoring.py` | 新增 `test_build_no_change_refreshes_stale_scoring_json`：`--dry-run` 不写、正式运行补齐 `sourceStats`、再次运行幂等 | 只使用临时目录与样例 payload，零联网、零真实凭据 |
| 测试工具与夹具 | `tests/tools/validate.mjs`、`dictionary.json`、`calibrate.mjs`；`tests/fixtures/*.seed.json` 等 | 将种子校验器 / 校准 CLI 与字典纳入仓库，补充 C.1 基线与迁移夹具 | 使 CI 自包含，不依赖本机 `output/` 目录 |

### 7.3 已知边界（本次不处理）

- `rec.rec`：脚本 V0.6.5 保留 REC 保护（目标停用时只给预览与「需先核对规则」提示，不自动勾选），待后续脚本版本放开自动勾选与改分。
- Rushing 位置模式：种子为 `By Position`（RB / OTHER 共 18 行），目标 ESPN 若为 `Same for All Positions` 需人工切换并保存；脚本不会代替用户点击 ESPN 保存。
- IDP / Punt 与停用项差异、部分启用项：脚本仅展示差异与预览，不承诺全部自动出现替换按钮。

### 7.4 合并后的上线核对

1. 合并 `dev → prod` 后执行一次正常同步（或 `sync-now.sh`），`build` 的 `NO_CHANGE` 分支会自动为线上 `scoring.json` 补齐 `sourceStats`；无需再手工重算。
2. 访问 `https://jumangfantasyfootball.cn/api/data/elite/scoring`，确认返回包含 `sourceStats`（约 58 项）；三盟同理。
3. 打开站点计分规则弹窗，确认「下载计分种子」可用、「如何运行种子」中的脚本链接可下载 `jffl-scoring.user.js`。
4. 确认无生产数据回退：本次合并只新增代码与静态资源，不修改线上 `preview-fusion/data/` 运行数据。

---

## 8. 本次整合 PR 改动：球员数据中心 V1.1.1 基础能力

> 对应 PR 标题：`feat(atlas): player data center V1.1.1 foundation`（源分支 `feat/atlas-player-center-v111` → 目标分支 `dev`，基线 `a507f0d`）。
> 本节随本次 PR 新增，用于说明该 PR 相对最新 `dev` 的全部改动；README 与 CI 兼容修复均为增量追加，不回退远端已有内容。

### 8.1 做了什么

在**保留原球员图鉴 `/atlas/` 默认入口**的前提下，增加 `?center=1` 试验性球员数据中心，整合基础球员列表、身份映射、IDP／多位置资格兼容，以及 ESPN 历史归档的市场字段离线解析能力。

1. **基础身份与基础名单（WB-03A）**
   - 新增 `src/players/identity.py`、`registry.py`、`cli.py`：个人身份键按 GSIS 优先 → `espn:<id>` → 待核对派生，禁止按姓名合并；基础身份／联盟与市场快照／球员图鉴三层分离。
   - 冻结图鉴 **890 人**的主位置、评级与收录门槛不变；未入图鉴 **20 人**仅获得 `base_identity_only` 基础身份，图鉴深链与排名均为空，不显示 0 分或假名次。
2. **IDP、多位置资格与 D/ST 独立实体（WB-03B）**
   - 新增 `preview-fusion/atlas/center-idp.js`，并调整 `center-list.js`：八位置、细位置、可用槽位、D/ST 团队实体与未知槽位策略；`eligibleSlots` 剔除 BE/IR，FLEX 仅视为阵容资格，不按槽位个数推算多位置资格。
   - D/ST 先判类型再校验负 ID，按已验证 NFL 队码派生 `DST:<队码>`，保留原负 ID，不取绝对值；无独立数据源时不新增空 DST 导航或虚构 32 队。
   - 仅在具备完整当前联盟／赛季／时点资格 scope 时启用资格筛选；切换联盟清空无效子位置与资格；默认列表、皮肤、规则查看器与旧直链（`player=00-0036442`）保持原状。
3. **市场字段离线解析与验证（WB-03C）**
   - 新增 `src/players/parse_market.py`、`lineup.py`：仅对本地已授权归档只读解析；保留来源／联盟／赛季／周次／观测时间／在册状态；`ownership.*`、四类 `draftRanksByRankType`、`percent*`、`stats` 四键分桶与三套伤病语义分别记录，不混用 STANDARD／PPR，不改写 JFFL 计分。
   - W13 双重验收：16 队／371 在册／19 D/ST／352 个人；ADP 正数 371；平均拍卖价正数 258、零 113；四类 draftRanks 各 371 且 `published` 全为 false；STANDARD 与 PPR 差异 99/371。真实明细仅存内存与临时测试 SQLite（已清理），不入库、不进 `dist/`、不提交 Git。
4. **跨端一致性与测试**：新增 63 条脱敏共享向量 `tests/fixtures/wb03_shared_vectors.json`，由 Python 与 JS 双端共同校验。

### 8.2 改动文件清单（相对 `a507f0d` 共 24 个文件：6 修改 + 18 新增）

| 层 | 文件 | 类型 | 说明 |
| --- | --- | --- | --- |
| 前端入口 | `preview-fusion/entries/atlas.js` | 修改 | 新增 `import '../atlas/center-idp.js'` |
| 前端数据中心 | `preview-fusion/atlas/app.js`、`atlas.css`、`index.html` | 修改 | 中心视图与容器，默认图鉴入口不变 |
| 前端数据中心 | `preview-fusion/atlas/center-identity.js`、`center-idp.js`、`center-list.js` | 新增 | 身份索引、IDP／资格兼容、基础身份行渲染 |
| 后端离线模块 | `src/players/__init__.py`、`identity.py`、`registry.py`、`lineup.py`、`parse_market.py`、`cli.py` | 新增 | 身份注册表、资格映射、市场离线解析与离线审计 CLI |
| 前端测试 | `tests/frontend/atlas-center-identity.test.mjs`、`atlas-center-espn.test.mjs`、`atlas-center-idp.test.mjs`、`atlas-center-list.test.mjs` | 新增 | 62 项离线单测 |
| 后端测试与夹具 | `tests/test_players_registry.py`、`test_players_market.py`、`tests/fixtures/wb03_shared_vectors.json`、`tests/fixtures/wb03_unmatched20_players.json` | 新增 | 33 项离线单测、63 条跨端共享向量与 20 人公开身份元数据子集夹具 |
| 测试工具 | `tests/tools/wb02-center-audit.mjs`、`wb02-center-espn.mjs` | 新增 | 离线身份索引审计与 CSV 导出 |
| 文档 | `README.md` | 修改 | 增量追加本节，说明本次 PR 改动 |

> **CI 兼容说明**：`tests/test_players_registry.py` 优先使用本地 `_pbp_cache/players.parquet` 做全量 2,940 节点断言；当 CI 无该本地缓存时，自动以 `tests/fixtures/wb03_unmatched20_players.json`（20 条公开身份元数据、不含市场明细与私人信息）构造临时 parquet，保证 20 人身份、GSIS 与主位置差异断言在无缓存环境仍完整执行。

### 8.3 明确不含项

- 不新增 ESPN 网络请求、不使用私人登录凭据。
- 不改正式数据库与 `SCHEMA_VERSION`（仍为 `1`），不执行 P0 迁移；不改计分规则、PBP 数据、调度器、全局工程配置、官网默认入口与页面布局。
- 不回退远端已有功能（NFL 个人情报站、最新首页／导航、调度器 PBP 覆盖率门禁、Vite 配置与格式/检查配置均未改动）。
- 不合并至 `prod`、不部署服务器；P0 入库与只读 API 留待后续授权（见 `WB-03_P0入库与接口建议.md`）。

### 8.4 验收摘要与已知边界

- 专项：前端 62/62、Python 玩家 33/33、三盟计分规则守卫 9/9、WB-02 身份审计 totals 与基线一致。
- 全量：相对基线**无新增失败**；Linux／CI 等价 LF 副本 `test:js` 140/140、`unittest` 247/247（1 skipped）、`build-long --dry-run` 0。Windows 既有 U1～U4 与首页 390px 横向溢出（`#week-stats` / `.standings-table`）均非本次引入，独立修复建议见 `WB-03.1_正式环境部署与回退方案.md`。
- 浏览器 390／768／1440：新列表 890 行，冷启动 `atlas-index.json` 1 次、`bye-weeks.json` 1 次、位置分片 0 次、外部 ESPN 请求 0 次；官网首页与 `<jffl-nfl-intel>` 挂载正常。
- 数据边界：`eligibleSlots=25`（W13 归档 30 条）无可靠证据，保持未知且不参与资格筛选；W13 为精英盟单一历史归档，`published=false` 与 `percentChange` 窗口待业务确认。

### 8.5 走查修订（PR #51 审阅反馈）

1. **单测结构不变量化**：`tests/test_players_registry.py` 在本地完整 `players.parquet` 路径下不再硬编码上游实时行数（2,940 / 2,914 / 2,024 / 2），改为断言 `totalNodes = personalNodes + teamEntityNodes`、`baseOnlyNodes = personalNodes - hasAtlasNodes`、`teamEntityNodes = 26` 等结构不变量；无本地缓存时仍以 20 人公开身份元数据夹具构造临时 parquet。
2. **复用 `src/common/` 基础设施**：`src/players/registry.py` 复用 `src.common.io.sha256_file()`，移除重复实现；通过 `src.common.config.list_configured_leagues()` / `resolve_league_context()` 按 `config/leagues/*.json` 动态发现联盟快照路径与 `defaultLeagueId`，不再硬编码三盟 ID 与路径。
3. **试验性数据中心按需加载**：`preview-fusion/entries/atlas.js` 移除中心模块静态导入；`preview-fusion/atlas/app.js` 仅在 `?center=1` 时按序动态 `import()` `center-identity.js` / `center-idp.js` / `center-list.js`。默认 `/atlas/` 入口包 `dist/bundles/atlas-index-*.js` 由 87.82 kB（gzip 29.15 kB）降至 51.94 kB（gzip 18.09 kB），中心代码拆为独立按需 chunk。隐藏的 `#atlas-center` 壳层 HTML 仍在页面模板中（约 8 kB 原始 / 约 2.5 kB gzip），后续可按需再拆。
4. **细节修复**：`center-list.js` 的 `dataSelector()` 对 CSS 属性选择器值转义反斜杠与引号；`app.js` 的 `onRetry` 同步强制重拉 `bye-weeks.json`。新增配置发现、选择器转义与重试回归测试。
5. **保留项**：`registry.py` / `parse_market.py` / `identity.py` / `center-list.js` 单文件偏大属试验性离线底座的可维护性后续项，本 PR 不做结构拆分。

---

## 9. 本次改动：WB-04A 基础名单与数据来源（`dev` 工作区）

> 对应任务书《WB-04A_V1.1.2_基础名单与数据来源_共享dev版.md》。直接在 `dev` 当前工作区开发，不新建分支；仅在 `?center=1` 试验入口增加「图鉴球员 / 基础名单」范围切换、来源与覆盖说明、无图鉴球员及 D/ST 的只读展示。默认 `/atlas/` 入口与现有页面行为不变。

### 9.1 做了什么

1. **脱敏基础名单导出（后端，离线）**
   - 新增 `src/players/base_list.py`（schema `wb04a-base-list-1`）：由 `registry.py` 的已核实身份派生，含图鉴球员、仅基础资料球员与 D/ST 团队实体；每行 17 字段白名单，不含经理 / 范特西所属队 / 阵容槽位 / IR / 伤病 / 得分 / 预计分 / 市场字段。`dataVersion` 为剔除 `generatedAt` 与 `dataVersion` 后规范化 JSON 的 SHA-256 前 16 位，与生成时间无关。
   - `src/players/cli.py` 新增 `--base-list-out`，输出路径必须位于仓库之外，否则退出码 2、不落盘。
   - 当前 W15 实测：936 行（图鉴 890 / 仅基础资料 20 / D/ST 26）；缺位置 1、自由球员 2、缺球队 2；历史 parquet 未被图鉴或名册快照观测的 2004 人不并入；W13 市场归档不纳入。
2. **本地只读预览服务**：新增 `src/players/preview_server.py`，仅允许绑定回环地址，固定路由 `/data/center/base-list.json`（`Cache-Control: no-store`），禁用目录列表与路径穿越；基础名单只从仓库外数据目录读取，不进 `dist/`、不进 Git。
3. **前端（仅 `?center=1`）**
   - 新增 `preview-fusion/atlas/center-base.js`：严格解析与校验（拒绝 HTML/404 响应体）、按「数据版本 + 联盟 + 赛季 + 范围」隔离缓存、8 秒超时、迟到响应丢弃、排序与筛选为纯函数。
   - `center-list.js` 增加「图鉴球员 / 基础名单」范围切换、`全部 / 有图鉴 / 仅基础资料 / D/ST` 筛选、来源与覆盖面板、缺源降级与独立重试；`app.js` / `index.html` / `atlas.css` 配合按需加载与三视口样式。
   - 默认 `/atlas/` 仍不加载中心分片；`?center=1` 首屏不请求基础名单，首次主动切换才请求，重复切换不重复抓取。
4. **测试**：`tests/test_players_base_list.py`（17）、`tests/test_players_preview_server.py`（11）、`tests/frontend/atlas-center-base.test.mjs`（14）、`tests/frontend/atlas-center-list.test.mjs` 扩充至 36 项。

### 9.2 改动文件清单（相对 `6195ae3` 共 13 个文件：7 修改 + 6 新增）

| 层 | 文件 | 类型 | 说明 |
| --- | --- | --- | --- |
| 后端 | `src/players/base_list.py` | 新增 | 脱敏基础名单生成、校验与 `dataVersion` |
| 后端 | `src/players/cli.py` | 修改 | 新增 `--base-list-out`（仓库外校验） |
| 后端 | `src/players/preview_server.py` | 新增 | 仅回环地址的本地只读预览服务 |
| 前端 | `preview-fusion/atlas/center-base.js` | 新增 | 基础名单解析、校验、缓存、排序筛选 |
| 前端 | `preview-fusion/atlas/center-list.js` | 修改 | 范围切换、基础名单视图、来源面板、降级重试 |
| 前端 | `preview-fusion/atlas/app.js` | 修改 | 按需加载与基础名单适配、规则/名单重试分离 |
| 前端 | `preview-fusion/atlas/index.html` | 修改 | 范围切换与来源面板容器 |
| 前端 | `preview-fusion/atlas/atlas.css` | 修改 | 三视口样式与 ≤480px 列压缩 |
| 测试 | `tests/test_players_base_list.py` | 新增 | 17 项离线单测 |
| 测试 | `tests/test_players_preview_server.py` | 新增 | 11 项（路由、404、路径穿越、目录列表禁用） |
| 测试 | `tests/frontend/atlas-center-base.test.mjs` | 新增 | 14 项 |
| 测试 | `tests/frontend/atlas-center-list.test.mjs` | 修改 | 新增 6 项，共 36 项 |
| 文档 | `README.md` | 修改 | 增量追加本节 |

### 9.3 明确不含项

- 不联网、不新增 ESPN 请求、不使用凭据、不改正式数据库与 `SCHEMA_VERSION`。
- 不导出私人名单、经理、范特西所属队、阵容槽位、IR、伤病、得分，不把 W13 市场归档当作实时榜。
- 不引入选秀设置、轮次或赛季模式；默认 `/atlas/` 入口、旧直链与规则查看器行为不变。
- 未提交、未推送、未建 PR、未合并 `prod`、未部署。

### 9.4 验收摘要与已知边界

- 专项：Python 28 项（17 + 11）与 JS 50 项（14 + 36）全部通过；`ruff check`、`ruff format --check`、新增/修改 Python 文件 `pyright` 0 error、`tsc`、ESLint、本次 5 个 JS/MJS 文件 Prettier 全部通过；`src.cli check --self-test --all-leagues` 退出码 0。
- 全量：`unittest discover` 279 项 1 项失败、`node --test tests/frontend/*.test.mjs` 161 项 2 项失败，均为 Windows/CRLF 基线问题（PBP manifest 哈希与 `build-long --dry-run`），与本次改动无关，需在 LF 环境复核；全仓 `pyright` 10 条 `fcntl` 亦为 Windows 基线。
- 浏览器（127.0.0.1 只读预览，390/768/1440）：默认入口无中心分片、无基础名单请求、旧列表首批 60 行与 `player=00-0036442` 详情正常；`?center=1` 首屏 4 个中心分片、0 次基础名单请求；首次切基础名单 1 次、重复切换仍 1 次、切盟后 2 次；三视口无页面级溢出与表内横向滚动。
- 缺源降级：未挂载基础名单时提示「基础名单暂未接入（只读数据源未提供），原图鉴仍可正常使用。」并提供重试，原图鉴不受影响。

---

## 10. 本次整合：WB-04S.2 基础名单统一供数、自动发布与读取合同（`dev` 工作区）

> 将 WB-04A.5 的 13 个候选文件（源码 + 测试）、WB-04S.1 发布器/路由原型与本轮赛季适配、并发保护、缓存及异常回退统一落地；不新增影子原型，不修改原始冻结备份。**暂未 Commit / Push / PR / Merge / Deploy**。

### 10.1 做了什么

1. **赛季适配（去除现场赛季硬编码）**
   - 目标赛季统一取 `config/league.json` 的 `defaultSeason`（当前 2026）；新增 `registry.resolve_target_season()`。`registry.py` 的图鉴来源标签动态为 `atlas-index-{season}`，`load_parquet_players(..., season=)` 按目标赛季筛选当前名录并返回 `season / lastSeasonRows`，历史行仅作身份映射；`lastSeason2026Rows` 仅在读取旧文档时作为兼容回退。
   - `base_list.py` 与前端 `center-base.js` / `center-list.js` 去除「W15」文案：图鉴覆盖期按 `weeksReg` 动态显示，名册快照按实际 `week` 显示，周次标签由数据派生；历史 W13 市场归档说明保留。
2. **独立运行目录（发布与读取共用）**
   - 运行目录必须通过 `JFFL_BASE_LIST_DIR` 显式配置（不得位于仓库、站点目录内，拒绝软链接与越界路径）；未配置只返回 `failed/runtime_dir_not_configured`，不影响原站与其他同步步骤。开发/联调只使用临时目录，dev 自动同步保持关闭。
   - 部署默认：PM2 `ecosystem.config.cjs` 以 `JFFL_BASE_LIST_ROOT`（默认 `/var/lib/jffl/base-list`）派生 `prod` 与 `dev` 两个独立目录，双环境（`jffl-prod` / `jffl-dev`）均分别注入隔离的 `JFFL_BASE_LIST_DIR` / `JFFL_CORE_RECAP_DIR` / `JFFL_DRAFT_DATA_DIR` 并开启 `JFFL_CORE_ROSTER_ENABLED=1`；`scripts/ops/sync-now.sh` 采用同一默认与透传规则。
3. **批次守卫与发布器**（新增 `src/players/publish.py`）
   - `check_input_batch()` 校验：目标赛季存在、已配置联盟快照齐全、`leagueId` 匹配、赛季一致、周次一致、时间可解析且不超前、图鉴赛季/非空/`weeksReg` 有效且 `max(weeksReg) <= 名册周`（否则 `atlas_ahead`）、`players.parquet` 存在；缺 `players.parquet` 明确报 `parquet_missing` 并保留同季上一有效版，不静默降级。
   - 快照超过 168 小时（可用 `JFFL_BASE_LIST_MAX_AGE_HOURS` 或参数覆盖）仅记 `snapshot_stale_warning:<slug>` 告警，不拒绝发布。
   - 跨进程互斥（`.base-list.lock`，锁等待默认 15 秒轮询重试）；**锁内**重新读取已有版本与输入并二次核对哈希，防止同周旧批次晚写（`stale_batch`）、跨周倒退（`stale_week`）与构建期间输入被改（`inputs_changed_during_build`）；相同版本不重写（`unchanged`）。
   - 原子写盘并回读 JSON 校验；失败按季回退 `kept_previous`（同季有效旧版继续供应）或 `unavailable`（禁止跨季供应）。发布函数与钩子入口永不向主流程抛出异常。
   - 结构化日志 `logs/base_list_publish.jsonl`（2 MB 轮转 `.1`）记录 `status`（`published / unchanged / kept_previous / unavailable / failed`）、`reason`、`targetSeason / targetWeek`、`servedSeason / servedWeek`、`dataVersion`、`lastSuccessAt`、`warnings`、`envName`，不写入名册或凭据。
4. **同步触发点（三入口）**
   - `scheduler.py`：`run_prod_sync_pipeline` 普通成功分支（长图之后）与 `_run_staged_panel_pbp_pipeline` 成功分支收尾调用 `_publish_base_list_nonblocking`；同步失败或熔断不调用；发布异常只回报状态，不改主同步退出码与 `SYNC_RESULT`。
   - `sync_atlas.py`：`run_offpeak_atlas_pipeline` 入库（prod / dev/mirror）后调用 `publish_after_sync`，异常被吞掉不影响图鉴结果。
   - `scripts/ops/sync-now.sh`：新增 `[3.5/4]` 步骤调用 `python -m src.players.publish --root "$live_root" --env-name prod`；即使失败仅输出 `[WARN]`，在 `set -euo pipefail` 下继续执行 `[4/4]` 并保持成功退出。
5. **读取路由与共享合同**（`src/server/app.py`）
   - 固定路由 `GET /data/center/base-list.json` 注册在 `/data/{slug}/{filename}` 通配路由之前；未配置、越界、软链接、缺失或校验失败一律 `404 {"detail":"Not found"}`，不回退静态目录副本。
   - 读取与发布复用同一 `validate_candidate_document`（顶层键、17 字段白名单、实体状态、证据枚举、计数复算、`dataVersion`、目标赛季、周次标签、体积上限 5 MB、隐私名称泄漏）；**先校验后比较 ETag**，无效文件即使请求带旧 ETag 也返回 404 而非 304。
   - 有效文件 `200` 返回原始 JSON 字节并带 `ETag`（SHA-256 前 16 位）与 `Cache-Control: no-cache`；`If-None-Match` 命中返回 `304`。
6. **前端缓存与按需加载**
   - `center-base.js` 的请求改为 `cache: 'no-cache'`：JS 内存缓存命中不发起 HTTP，`force` 刷新走浏览器 HTTP 重验证并取回新版本；默认 `/atlas/` 仍不加载任何 `center-*.js`，仅在 `?center=1` 且主动切换基础名单时按需加载与请求。
   - `app.js` 图鉴状态横幅在赛季缺失时显示「赛季未提供」，不再回退硬编码年份。

### 10.2 改动文件清单（相对 `6195ae3` 基线）

- **A.5 修复/保留候选（13）**：`src/players/base_list.py`、`src/players/cli.py`、`src/players/preview_server.py`、`preview-fusion/atlas/center-base.js`、`center-list.js`、`app.js`、`index.html`、`atlas.css`、`tests/test_players_base_list.py`、`tests/test_players_preview_server.py`、`tests/frontend/atlas-center-base.test.mjs`、`tests/frontend/atlas-center-list.test.mjs`、`README.md`（本节及 §9 之后增量）。
- **S.1 移植/改造（6）**：`src/players/registry.py`、`src/players/publish.py`（原型升格）、`src/server/app.py`、`src/server/scheduler.py`、`src/sync_atlas.py`、`scripts/ops/sync-now.sh`。
- **S.2 新增/整合（7）**：`ecosystem.config.cjs`（PM2 独立运行目录）、`tests/players_publish_fixture.py`、`tests/test_players_publish.py`、`tests/test_players_publish_routes.py`、`tests/test_players_publish_triggers.py`、`tests/frontend/ecosystem-config.test.mjs`；另 `tests/frontend/atlas-center-base.test.mjs` 增补 3 项、`tests/frontend/atlas-center-list.test.mjs` 文案随赛季中文化。
- 最终逐文件 SHA-256 / LF 哈希 / 字节数与变更类型见交付包 `manifest.json`。

### 10.3 测试与验收边界

- 新增/更新离线用例：`tests/test_players_publish.py`（批次守卫、校验、并发锁竞争与旧批次、跨季、日志与 CLI）、`tests/test_players_publish_routes.py`（路由、ETag/304、无效文件、隔离、静态回退）、`tests/test_players_publish_triggers.py`（调度器普通/分级流水线、图鉴管线、`sync-now.sh` 严格模式与配置透传）、`tests/players_publish_fixture.py`（合成三联盟 + 临时 parquet，不依赖真实名册或私人缓存）、`tests/frontend/ecosystem-config.test.mjs`。
- 本地 Windows 已通过：上述名单相关专项（`test_players_publish` 30、`routes` 8、`triggers` 10、`test_players_base_list` + `test_players_registry` + `test_players_preview_server`）、`test_scheduler` / `test_sync_pbp_and_atlas` / `test_server` 回归（仅既有 CRLF `pbp-manifest` 哈希基线项失败）、前端新增用例。
- **待验证（未宣称已通过）**：本轮未在 Linux 环境执行完整 `npm run check:all`（Windows 下 `.venv/bin/*`、`pyright` 的 `fcntl`、历史 Prettier 与 CRLF 哈希为既有基线差异）；**真实服务器配置、`players.parquet` 缓存存在性、真实周次数据与上线效果均待 Linux 验收与部署前核对**。
- 明确未做：未 Commit / Push / 建 PR / 合并 / 部署；未登录或修改生产服务器；未执行真实数据同步；未修改原始 A.5 冻结包与 manifest。

### 10.4 接入与回退

- 接入：部署新代码后，在 PM2 配置设置 `JFFL_BASE_LIST_ROOT`（默认 `/var/lib/jffl/base-list`，确保 `prod` / `dev` 子目录由运行用户可写），重启 `jffl-prod` 与 `jffl-dev`；手动同步使用同一 `sync-now.sh` 即可自动派生 `prod` 目录。首次同步成功后 `logs/base_list_publish.jsonl` 应出现 `published` 记录，`/data/center/base-list.json` 返回 200 与 ETag。
- 回退：若需停用，仅需从 PM2 与同步脚本环境中移除 `JFFL_BASE_LIST_DIR`（或设置指向仓库外不可写/空目录），页面路由将返回 404 并按既有降级逻辑回退原图鉴展示；旧静态副本不会被命中。整体回退时按 `dev → prod` 的 Revert 流程或恢复上一版本即可，运行目录中的 `base-list.json` 不进入 Git 与构建产物。
