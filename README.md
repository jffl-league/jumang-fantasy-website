# 巨蟒橄榄球范特西联盟 · 周报站与数据链路

JFFL（巨蟒橄榄球范特西联盟）周报静态站及 ESPN / NFLverse 数据同步链路。本项目为**独立非官方**的范特西竞技社群项目，与 National Football League (NFL)、ESPN 及 nflverse 项目无任何隶属、授权、赞助或背书关系。

- **AI 工程规范与模块化原则（唯一权威主源）**：[AGENTS.md](AGENTS.md)
- **协作者操作指南、分支流程与规范验真**：[COLLABORATION.md](COLLABORATION.md)
- **服务器运维、四轨自动调度与海外代理手册**：[docs/OPS.md](docs/OPS.md)

---

## 1. 项目结构

```
Jumang_fantasy/
├── .github/workflows/ci.yml     PR / 分支质量门禁 CI（运行 npm run check:all）
├── config/                      双层业务配置（rules/common.json + leagues/*.json + league.json）
├── docs/OPS.md                  服务器运维、四轨调度与海外隧道代理手册
├── scripts/ops/                 服务器运维脚本（deploy-prod / deploy-dev / sync-now / status）
├── src/                         Python 核心包（统一入口：python -m src.cli <command>）
│   ├── cli.py / sync.py         统一 CLI 与全流程编排器（fetch → build → pbp → atlas → long → deploy）
│   ├── common/                  公共基础设施（config / io / time_fmt / network / http_tunnel / job_status / protocol / logging）
│   ├── espn/                    ESPN 抓取（流式进度/超时重试）、检查点窗口、凭据体检与归档
│   ├── league/                  league.json 构建、阵容解析、比分对账、红黑榜重算与放行体检
│   ├── models/                  季后赛概率、分区锁定与种子枚举模型
│   ├── scoring/                 多盟 JFFL 69 项计分规则解析与纯函数计分器
│   ├── pbp/                     nflverse Parquet 缓存（分片下载/镜像回退）与 PBP 胜率曲线导出
│   ├── atlas/                   球员图鉴 DuckDB 聚合、评分守卫、数据加载（loader.py）与分片构建（builder.py）
│   ├── players/                 球员注册表、基础名单发布、核心名单策略与选秀复盘/快照供给
│   ├── db/                      SQLite 3 (WAL) 存储、幂等导入与状态查询
│   ├── server/                  FastAPI 后端（路由按域拆分）、/ops/ 只读监控与自动同步调度器（scheduler*.py）
│   └── deploy/                  .live-release 回滚发布、EdgeOne 部署与白名单 zip 打包
├── preview-fusion/              静态站源码（经 Vite 构建至 dist/ 发布）
│   ├── index.html               主页面入口（双皮肤：荣耀版 / 经典版）
│   ├── entries/                 Vite MPA ESM 入口（main.js / atlas.js / intel.js / ops.js）
│   ├── shared/                  多页共享工具与导航壳层（utils.js / site-nav.js）
│   ├── atlas/                   球员图鉴与数据中心（roster-view / center-bridge / center-list* / center-views* / center-weekly* / center-recap*）
│   ├── intel/                   AI 个人情报包生成器（零 Cookie 纯前端 Markdown 导出）
│   ├── scoring/                 只读计分规则查看器、统一规则 Store 与计分种子导出
│   ├── ops/                     隐藏只读运维监控面板（需 JFFL_OPS_TOKEN）
│   ├── userscripts/             站点托管的油猴脚本（jffl-scoring.user.js，V0.6.5）
│   ├── data/                    各盟赛况、PBP 快照、红黑榜与同步健康状态数据
│   └── build-long.cjs / longreport.cjs  周报长图增量构建与 DOM 渲染模板
├── tests/                       离线单元测试与规范卫生门禁（Python unittest + Node test）
├── ecosystem.config.cjs         PM2 双环境隔离配置（jffl-prod :8765 / jffl-dev :8766）
├── vite.config.mjs              Vite 多页构建与静态资产复制配置
├── pyproject.toml               Python 元数据、Ruff 与 Pyright 配置
├── eslint.config.mjs / .prettierrc.json / jsconfig.json  JS 静态检查、格式化与 checkJs 配置
├── requirements.txt / package.json  显式运行时与开发依赖清单
└── .env.example                 环境变量清单（敏感键留空）
```

### 1.1 核心能力与工程保障

- **跨平台与三级凭据隔离**：兼容 Linux / macOS / Windows 路径与 Chrome 自动探测；凭据严格按 **`进程环境变量 > /etc/jffl/env.d/*.env > 根目录 .env`** 注入，全链路递归脱敏，零落盘入库。
- **前端多页构建与全站时间本地化**：Vite MPA 构建 `dist/` 内容哈希资源，Service Worker 升级 `jffl-pwa-v2` 配合 PWA 安装引导与双皮肤自适应；`preview-fusion/shared/utils.js` 统一提供 `YYYY/MM/DD HH:mm[:ss]` 本地化时间与 `?tz=` / 浏览器时区换算（`longreport.cjs` 保留显式基准时区与 `--tz` 覆盖）。
- **多盟规则引擎与球员数据图鉴**：`config/rules/common.json` + `config/leagues/*.json` 双层合并驱动精英盟、新人盟与工资帽盟；`src/atlas/` 与 `preview-fusion/atlas/` 实现 69 项可信计分规则单一来源校验（彻底移除旧 39 项默认模板）、DuckDB 聚合、`inputsSha256` 增量跳过、7 档 `E–S+` 分位评级、8 位置交互面板与数据中心（含 2026 选秀复盘、2027 快照与逐周趋势）。
- **SQLite (WAL) 后端与智能自动调度**：DuckDB 离线批处理 Parquet，SQLite WAL 承载线上并发读与历史快照，FastAPI 透明托管 `/api/*`、`/data/*`、`/atlas/data/*`（含 ETag/304 与只读连接）；内置四轨自动同步调度器（周四开新周快轨、比赛日/周二翻周并行主轨、长图后置轨、低谷图鉴预热 + 周四 Stat Corrections 补跑），支持 `prod` / `dev` 双槽隔离与失败回滚。
- **AI 情报包（`/intel/`）与隐藏运维面板（`/ops/`）**：`/intel/` 生成高密度事实档案 Markdown（69 项规则压缩 + 区间 + 双模式互斥）；`/ops/` 通过 `JFFL_OPS_TOKEN` 鉴权（未配置 fail-closed 返回 `503`），实时聚合后台任务心跳（`active-job.json`）、调度状态、多盟新鲜度、出站网络与隧道路由监控（`/api/ops/network`）及脱敏日志。
- **全站观测、可控隧道重试与运维心跳**：`src/common/network.py` 统一记录全站出站路由至 `logs/network-route.jsonl`（7 天 TTL，无写权限时只读回退旧文件）；`src/common/http_tunnel.py` 支持直连优先、超时/卡流切换备用隧道（大文件限并发）与按域名策略覆写；`src/common/job_status.py` 输出 `data/active-job.json` 心跳、`[HEARTBEAT]` 日志透传、`status.sh --watch` 与 `src.cli logs --tz` 时区转换。
- **质量门禁与规范体系**：`AGENTS.md` 为唯一 AI 规范主源，`COLLABORATION.md` 承接人类协作 SOP 与验真方法，`tests/test_repo_hygiene.py` 自动拦截根目录零散 `.py`、规则引流漂移、个人路径硬编码与 `.env.example` 泄漏；核心业务与 UI 控制器已完成 Phase 3 / 3B / 3C 模块化拆分，共享工具收敛至 `src/common/` 与 `preview-fusion/shared/`。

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

### 2.2 同步最新 ESPN 数据（需要凭据）

私有联盟需要 `ESPN_SWID`、`ESPN_S2`（若新人盟使用独立账号，可另配 `ROOKIE_ESPN_SWID`、`ROOKIE_ESPN_S2`）；EdgeOne 部署另需 `EDGEONE_API_TOKEN`。复制 `.env.example` 为 `.env` 配置即可。

```bash
# 0. 初始化本地 Python 虚拟环境与 Node 依赖（Windows 将 .venv/bin 换为 .venv\Scripts）
python3.13 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install "ruff>=0.9.0" "pyright>=1.1.390"
npm install

# 1. 凭据自检、探测新盟与放行逻辑自检
.venv/bin/python -m src.cli fetch --check-credentials
.venv/bin/python -m src.cli discover
.venv/bin/python -m src.cli check --self-test --all-leagues

# 2. 推荐：一条命令串联全流程（支持 --all-leagues 与 --dry-run）
.venv/bin/python -m src.cli sync --root . --all-leagues --deploy --dry-run
.venv/bin/python -m src.cli sync --root . --all-leagues --deploy

# 3. 分步按需执行（可通过 --league <slug> 指定联盟，默认 elite）
.venv/bin/python -m src.cli fetch --root . --season 2026 --week 14
.venv/bin/python -m src.cli build --root . --checkpoint <A|B|C|D|E|F>
.venv/bin/python -m src.cli pbp --root . --season 2026 --week 14
.venv/bin/python -m src.cli atlas inspect --season 2026 --offline
.venv/bin/python -m src.cli atlas build --season 2026 --offline
node preview-fusion/build-long.cjs --root=. --dry-run

# 4. 查看结构化同步日志与全站网络路由统计（支持 --tz <IANA>）
.venv/bin/python -m src.cli logs --limit 10
.venv/bin/python -m src.cli logs --network --hours 24 --by-hour
```

### 2.3 代码检查、格式化与回归测试（提交前门禁）

```bash
npm run test:py     # Python 离线单测（含 tests/test_repo_hygiene.py）
npm run test:js     # 前端离线单测
npm run check:all   # 全量门禁：Ruff + Pyright + ESLint + Prettier + tsc + 单测 + 自检 + 长图干跑
```

[ci.yml](.github/workflows/ci.yml) 会在 `dev` / `prod` 的 `push` 与 `pull_request` 上自动运行 `npm run check:all`。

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

## 5. 协作与运维入口

- **AI 工程规范**：[AGENTS.md](AGENTS.md)（分支红线、目录归属、公共层与模块化拆分原则、提交前门禁）。
- **人类协作与规范验真**：[COLLABORATION.md](COLLABORATION.md)（`dev` / `prod` 双分支流程、一键回滚、多 AI 工具 10 秒验真法与排查步骤、PR 描述约定、权限管理）。
- **服务器运维与代理加速**：[docs/OPS.md](docs/OPS.md)（`scripts/ops/` 四条命令、代码与数据分离、四轨自动调度、`/ops/` 监控启用、海外反向 SSH 隧道与网络路由统计）。

---

## 6. 待办事项

### 运维与线上演进

- [ ] **EdgeOne 域名源站切流**：待浏览器目视确认后在 EdgeOne 控制台切换域名源站至腾讯云实现无感升级。
- [ ] **观察自动同步与隧道路由实测**：持续观察 `logs/network-route.jsonl`（切换 `JFFL_TUNNEL_PROXY` 后 2–3 天数据）、`nflverse` ETag 探针、子进程同步及 `prod.db` → `dev.db` 镜像运行。
- [ ] **日志轮转与临时文件清理**：为 `pm2-*.log` 配置 `pm2-logrotate`（或系统 `logrotate`），定期清理 `/tmp/jffl-*` 历史临时脚本及过期备份目录。
- [ ] **服务器安全与内存瘦身**：确认全员 SSH 公钥免密稳定后关闭 `PermitRootLogin` 与 `PasswordAuthentication`；确认无其他业务依赖后停用闲置 PostgreSQL 服务。
- [ ] **通知与可选自动发版**：新增 `src/common/notify.py` 接入企业微信 / 飞书群机器人推送同步与告警结果；按需新增 `push prod` SSH 自动触发 `src.cli release` 工作流。

### 产品功能规划

- [ ] **精简对局大盘筛选栏**：移除「本周所有对局推演大盘」下「全部 / 已结束 / 进行中」筛选按钮，减少移动端无用占位。
- [ ] **D/ST 范特西专项图鉴**
- [ ] **周报阵容点击直达球员图鉴**
- [ ] **跨赛季切换**（待 2027 新赛季开始后接入）
