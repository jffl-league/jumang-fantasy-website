# 服务器运维与海外出口代理手册

本手册承接 JFFL 线上服务器（`jffl-prod` / `jffl-dev`）的日常发版、四轨自动同步、运行时数据保护、`/ops/` 只读监控与海外反向隧道代理配置。

- 仓库现状与待办见 [README.md](../README.md)。
- 分支协作与多 AI 工具规范验真见 [COLLABORATION.md](../COLLABORATION.md)。
- AI 工程规范唯一主源见 [AGENTS.md](../AGENTS.md)。

---

## 1. 日常发版与运维脚本（`scripts/ops/`）

脚本支持通过 `JFFL_ROOT`、`JFFL_USER`、`JFFL_PYTHON` 环境变量覆盖默认路径，日志与时间默认支持 `--tz <IANA>` 或 `TZ=...` 自动转换时区：

| 脚本 | 执行命令 | 作用 |
| --- | --- | --- |
| [deploy-dev.sh](../scripts/ops/deploy-dev.sh) | `sudo bash /srv/jffl/scripts/ops/deploy-dev.sh` | 拉取 `origin/dev` → 构建 `dist/` → 热重载 `jffl-dev`（`:8766`）→ 健康检查（失败自动回滚）→ 默认从 `.live-release` 镜像数据到 `dev.db` |
| [deploy-prod.sh](../scripts/ops/deploy-prod.sh) | `sudo bash /srv/jffl/scripts/ops/deploy-prod.sh` | 拉取 `origin/prod` 到 `.live-release` → 构建 `dist/` → 热重载 `jffl-prod`（`:8765`）→ 健康检查（失败自动回滚） |
| [sync-now.sh](../scripts/ops/sync-now.sh) | `sudo bash /srv/jffl/scripts/ops/sync-now.sh` | 手动触发一次全盟限速同步（`flock` 防并发、盟间智能错峰、`401/403/429` 熔断、先入库再后置渲染长图、免 `build:web`，并刷新 `sync-scheduler-state.json`） |
| [status.sh](../scripts/ops/status.sh) | `bash /srv/jffl/scripts/ops/status.sh --tz Asia/Shanghai` | 只读总览：双环境 Git 版本、`/api/health`、正在运行的后台任务（`data/active-job.json`）、隧道与近 24h 网络路由摘要、`auto-sync.log` 最近 15 行（支持 `--watch [秒]` 一键盯盘） |
| [setup-maintenance.sh](../scripts/ops/setup-maintenance.sh) | `sudo bash /srv/jffl/scripts/ops/setup-maintenance.sh` | 幂等安装 `/etc/logrotate.d/jffl`（`pm2-*.log` 与 `cleanup.log` 轮转，零常驻内存）与 `/etc/cron.d/jffl-cleanup`（每日低谷期清理过期备份与旧 `/tmp/jffl-*`；支持 `--dry-run` 预览） |

### 常用排查与熔断命令

```bash
# 实时查看自动调度器日志（单文件 5 MB、最多保留 3 份）
tail -f /srv/jffl/logs/auto-sync.log

# 人工一键暂停 / 恢复后台自动同步（立即生效）
sudo touch /etc/jffl/sync.paused   # 暂停
sudo rm -f /etc/jffl/sync.paused   # 恢复

# 查看近 24h 全站出站网络路由统计
sudo -u jffl -H env PYTHONPATH=/srv/jffl/.live-release /srv/jffl/.venv/bin/python \
  -m src.cli logs --root /srv/jffl/.live-release --network --hours 24 --by-hour

# 预览 / 执行过期备份目录（保留最近 10 份且超 7 天才删）与旧 /tmp/jffl-* 清理
.venv/bin/python -m src.cli cleanup --root /srv/jffl --clean-tmp --dry-run
sudo bash /srv/jffl/scripts/ops/setup-maintenance.sh --dry-run
sudo bash /srv/jffl/scripts/ops/setup-maintenance.sh
```

> **维护说明**：`setup-maintenance.sh` 选用系统自带 `logrotate`（`daily`、`maxsize 10M`、`rotate 7`、`compress`、`delaycompress`、`copytruncate`），避免在小内存服务器上常驻 `pm2-logrotate` Node 进程；定时任务默认每日 `04:15` 以 `jffl` 用户运行 `python -m src.cli cleanup`。

---

## 2. 代码与数据分离保障

- **运行时数据自动保护**：发版默认在 `git reset --hard` 前后自动备份与恢复 `preview-fusion/data/`、`preview-fusion/atlas/data/`、`preview-fusion/周报长图.png`、`preview-fusion/build-info.json`（显式传 `--no-preserve-data` 可强制放弃本地数据）。
- **SQLite 数据库不覆盖**：发版与 PM2 重启**不会覆盖**已存在的 `prod.db` / `dev.db`（仅在库文件缺失或显式传 `--ingest` 时入库）；`deploy-dev.sh` 传 `--no-preserve-data` 或 `--ingest` 时改为从 `dev` 工作树直接入库，便于合入 `prod` 前验收新数据。
- **实时心跳与防假死**：所有同步 / 图鉴 / PBP / 发版任务启动时原子写入 `data/active-job.json` 并节流刷新；`scheduler.py`、`sync_atlas.py`、`sync_pbp.py`、`deploy/live.py` 流式透传子进程 `stderr`，每 30–60s 追加 `[HEARTBEAT]` 至 `logs/auto-sync.log`。
- **小内存服务器优化**：长图渲染（`build-long.cjs` / `longreport.cjs`）启用 `sharp.cache(false)` / `sharp.concurrency(1)` 与 Chromium `--disable-dev-shm-usage`；所有子进程调用通过 `clean_subprocess_env()` 剥离 PM2 残留 `NODE_CHANNEL_FD` 防 `SIGABRT`。
- **共享 Parquet 缓存**：支持 `JFFL_PBP_CACHE_DIR` 共享缓存；大文件（`>= 2 MiB` 且支持 `Accept-Ranges: bytes`）默认 4 路并发 `Range` 分片下载（可用 `JFFL_NFLVERSE_RANGE_WORKERS` 调整，`1` 关闭），并支持可选镜像前缀 `JFFL_NFLVERSE_MIRROR`（不带凭据、强制校验 `sha256`、异常回退直链）。

---

## 3. 自动同步四轨调度（`src/server/scheduler.py`）

`prod` 默认开启、`dev` 默认关闭，支持热感知外部 `sync-scheduler-state.json` 更新并自动镜像 `prod.db` → `dev.db`：

1. **开新周面板快轨（周四 A）**：美东周四 `06:05–06:25 ET`（EDT `18:05–18:25` / EST `19:05–19:25 BJT`），仅跑 `fetch + build`（`--skip-pbp --skip-long --skip-atlas`），不在赛前干等 nflverse 下载。
2. **比赛日 / 收官并行主轨（线 1+2）**：
   - 赛后首探按末场开赛后 `+4.0h ~ +4.5h` 触发（常规夜赛不早于次日 `00:45–01:05 ET`，自动跟随夏/冬令时）；先发 `api.github.com` 轻量探针（异常回退直链 `HEAD`），未出则 20–40 分钟随机退避复查（最多 12 次），若提前耗尽则追加 1 次次日 `05:20–05:40 ET` 日更兜底。
   - 周二翻周收官锚定美东 `03:25–03:50 ET`（`--checkpoint F`，6h 内幂等执行）；若仍有联盟 `phase != "closed"` 或遇临时异常，30–45 分钟后自动复查（最多 2 次）。
   - 后台并行拉取 `pbp --sync-cache-only --tables core`，主线先跑 ESPN 面板并立即第一次入库 SQLite；待 `core` 就绪后调用 `src.sync_pbp` 刷新胜率图并第二次入库。
3. **长图后置轨（线 3）**：核心数据入库后由 `src.sync_long` 后置渲染多盟周报长图，彻底移除数据同步链路的 `npm run build:web`。
4. **低谷期图鉴与缓存预热轨（线 4）+ 周四 Stat Corrections 补跑**：
   - 常规每日 `03:10–03:50 BJT` 独立运行 `src.sync_atlas`（休赛期 `[首战-7d, 末战+10d]` 外自动降频为每周四一次）。
   - 美东周四 `05:30–05:55 ET`（仅过去 1–6 天有比赛时）补跑 `run_offpeak_atlas_pipeline(..., refresh_pbp=True)`，独立用 `lastStatCorrectionDate` 去重并先于开新周。

### 启用 `/ops/` 只读监控面板

在 `/etc/jffl/env.d/main.env`（或本地 `.env`）配置 `JFFL_OPS_TOKEN=<自定义随机口令>` 并重启服务后，访问 `https://<域名>/ops/` 或 `http://<地址>/ops/` 输入口令查看（留空时 `/api/ops/*` fail-closed 返回 HTTP `503`）。

面板聚合以下只读接口（均强制 `Cache-Control: no-store` 与脱敏）：
- `GET /api/ops/overview`：调度器状态、顶部 `active-job.json` 实时心跳与进度条、多盟/图鉴新鲜度、PBP 缓存与同步历史。
- `GET /api/ops/network`：合并多运行目录 `logs/network-route.jsonl`（默认 24h，支持 72h / 7 天、`host` / `route` / `failed_only` / `switched_only` 筛选），展示 `Host × 路由` 汇总、逐次尝试明细及脱敏隧道策略状态（不暴露代理地址或凭据）。
- `GET /api/ops/logs`：`auto-sync.log` 尾部检索与按本地时区换算显示。

---

## 4. 海外出口代理加速与网络路由日志

中国大陆云服务器直连 `lm-api-reads.fantasy.espn.com` 偶发极慢或超时，可通过一台海外常驻主机建立反向 SSH 隧道提供本机回环 HTTP/CONNECT 代理（HTTPS 经 `CONNECT` 透传，Cookie 全程端到端 TLS 加密）。

### 4.1 出口节点部署（海外常驻主机 + PM2）

在海外常驻主机仓库外目录托管两个 PM2 进程并 `pm2 save`：

- `jffl-proxy`：仅监听 `127.0.0.1:18080` 的轻量 HTTP/CONNECT 代理（仅放行 `80/443`，内置回环/私网 IP 拦截防 SSRF，不记录 Cookie / 鉴权头）。
- `jffl-proxy-tunnel`：主动建立反向隧道映射至云服务器回环地址（建议配 `restart_delay: 5000` 与 `min_uptime: '10s'`）：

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

### 4.2 云服务器侧启用

**方案 A（默认推荐）：直连优先 + 超时/卡流自动切换隧道 + 路由统计**

仅配置 `JFFL_TUNNEL_PROXY`（兼容旧 `JFFL_ESPN_FALLBACK_PROXY`）：首轮强制直连（硬超时默认 `20s`）；仅在超时 / 断流 / 低速卡流（`JFFL_NET_STALL_TIMEOUT=30` / `JFFL_NET_MIN_SPEED_KBS=8`） / `5xx` 重试时切换备用隧道（`401/403/404/429` 仍立即熔断），大文件切隧道自动限并发 `JFFL_NET_TUNNEL_RANGE_WORKERS=1`。支持 `JFFL_NET_HOST_POLICY` 按域名覆写策略（`direct_first` / `tunnel_first` / `direct_only`）。路由明细写入 `logs/network-route.jsonl`（默认 7 天 TTL，可用 `JFFL_NETWORK_LOG_TTL_DAYS` 覆盖）。

```bash
sudo tee /etc/jffl/env.d/proxy.env >/dev/null <<'EOF'
JFFL_TUNNEL_PROXY=http://127.0.0.1:18080
JFFL_NET_DIRECT_TIMEOUT=20
JFFL_NET_TUNNEL_RANGE_WORKERS=1
EOF
sudo chown --reference=/etc/jffl/env.d /etc/jffl/env.d/proxy.env
sudo chmod 640 /etc/jffl/env.d/proxy.env
sudo -u jffl -H env -u HTTPS_PROXY -u HTTP_PROXY -u https_proxy -u http_proxy \
  pm2 restart jffl-prod jffl-dev --update-env
```

**方案 B（备选）：全量环境变量 `HTTPS_PROXY` 零代码代理**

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

### 4.3 服务端 `sshd` 心跳保活（推荐）

```bash
sudo tee /etc/ssh/sshd_config.d/99-jffl-keepalive.conf >/dev/null <<'EOF'
ClientAliveInterval 30
ClientAliveCountMax 3
EOF
sudo sshd -t && sudo systemctl reload ssh
```

### 4.4 连通性验收与统计查询

```bash
ss -tln | grep :18080
curl --compressed --max-time 15 -o /dev/null -sS \
  -w "direct: %{time_total}s HTTP=%{http_code}\n" \
  "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026"
curl --compressed --max-time 20 -x http://127.0.0.1:18080 -o /dev/null -sS \
  -w "proxy:  %{time_total}s HTTP=%{http_code}\n" \
  "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/2026"

# 聚合统计（host × route，含成功率、P50/P95、流量与均速 KB/s）
.venv/bin/python -m src.cli logs --root /srv/jffl/.live-release --network --hours 24 --by-hour
# 最近 20 条原始明细
.venv/bin/python -m src.cli logs --root /srv/jffl/.live-release --network --raw --limit 20
```

### 4.5 随时回退直连

```bash
sudo rm -f /etc/jffl/env.d/proxy.env && sudo -u jffl -H pm2 restart jffl-prod --update-env
# 出口主机按需停用：
pm2 stop jffl-proxy jffl-proxy-tunnel
```
