# 协作者操作指南与 SOP

本文件面向人类协作者，统一说明分支协作、多 AI 工具工作区对齐、PR 描述、凭据隔离与服务器日常运维流程。

- 仓库现状、架构与待办见 [README.md](README.md)。
- AI 编码规范与目录/契约红线（唯一权威主源）见 [AGENTS.md](AGENTS.md)。

## 1. 分支协作流程（`dev` / `prod`）

本仓库采用双分支机制：

- **`dev`（日常开发分支）**：所有重构、新功能开发、文档更新与本地校验一律提交到 `dev`。**严禁**直接向 `prod` 提交未经验证的改动。
- **`prod`（生产发布分支）**：对应线上 `jffl-prod`（`.live-release`），仅通过 **`dev` → `prod` Pull Request（Merge Commit）** 合入。

标准流程：

```bash
# 1. 拉取最新 dev 并开始开发
git checkout dev
git pull origin dev

# 2. 提交前跑通本地全量门禁
npm run check:all

# 3. 推送到 origin/dev 并在 GitHub 发起 dev → prod PR（Merge Commit）
git push origin dev
```

**一键回滚**：若 `prod` 合入后出现异常，直接在 GitHub 对应 PR 页面点击 **Revert** 生成回滚 PR 并合并；或在本地执行 `git checkout prod && git revert -m 1 HEAD && git push origin prod`。

## 2. 多 AI 工具协作实操（OpenAI Codex / WorkBuddy / CodeBuddy / Antigravity）

不同 AI 编码工具自动加载的规则入口不同，但共同规范**唯一主源**始终是根目录 [AGENTS.md](AGENTS.md)：

| 工具 | 自动读取入口 | 说明 |
| --- | --- | --- |
| OpenAI Codex（CLI / App / IDE / Web） | `AGENTS.md`（原生自动读取） | 在仓库根目录启动即生效；避免同目录放置冲突的 `AGENTS.override.md`；普通 ChatGPT 网页对话不会自动扫描仓库规则 |
| WorkBuddy / CodeBuddy | `CODEBUDDY.md` + `.codebuddy/rules/project-standards.mdc` | 极短引流槽，统一指向 `AGENTS.md` |
| Antigravity / 其他 Agent | `AGENTS.md`（及各自本地私有规则） | 本地私有规则通过 `.git/info/exclude` 排除，勿提交 |

### 每次开工前必做 3 步（避免 AI 走偏）

1. **打开正确的仓库根目录**：在 IDE / Codex / WorkBuddy 中打开包含 `AGENTS.md`、`src/`、`preview-fusion/` 的仓库根目录，切勿只打开子目录或桌面副本。
2. **新会话先验真**：开新对话后，先确认当前位于 `dev` 分支，并用下方「10 秒验真法」确认 AI 已加载 [AGENTS.md](AGENTS.md)。
3. **坚持单任务闭环**：一次只让 Agent 做 1 个清晰任务 → 跑通相关检查/单测 → 原地更新 `README.md` 对应章节/待办 → 在 `dev` 创建干净的 commit。

### 如何确认工程规范已正确加载（10 秒验真与排查）

开新会话时，直接向 AI 发送这一句测试：

> `当前仓库的分支规范、模块拆分原则、README 边界和提交前门禁分别是什么？`

**答对以下 5 条要点，才说明规范已真正生效：**

1. **分支纪律**：日常开发一律落 `dev`，经 `dev → prod` Pull Request（Merge Commit）合入，严禁直推 `prod`。
2. **模块拆分与公共层原则**：共享层（`src/common/`、`preview-fusion/shared/`）仅收口 ≥2–3 处独立调用方复用的通用逻辑，软上限放宽至 ~1,000–1,500 行；业务 / 编排 / UI 控制层按职责拆分为目标 ~300–700 行/模块；CSS、JSON 配置、静态查找表及 `jffl-scoring.user.js` 单文件分发脚本豁免行数限制。
3. **目录分层与统一 CLI**：严禁在根目录新增零散 `.py` 脚本，Python 执行入口统一收口至 `python -m src.cli <command>`。
4. **`README.md` 边界**：只原地维护现行架构、核心能力、运行入口与未完成待办；不追加单次 PR / 发版的「本次改动」或测试摘要（过程明细归位 Git Commit / PR Description）。
5. **提交前门禁**：提交前必须跑通 `npm run check:all`（含 Python `ruff`/`pyright`、JS `eslint`/`prettier`/`tsc checkJs`、离线单测、`tests/test_repo_hygiene.py` 与链路自检）。

**如果 AI 没答全，按 3 步排查：**

1. 确认工具（Codex / WorkBuddy / IDE）打开的是包含 `AGENTS.md` 的**仓库根目录**（不是上级目录或子目录），且不是无法扫描仓库文件的普通 ChatGPT 网页聊天。
2. 确认本地已拉取最新规范：`git checkout dev && git pull origin dev`。
3. 按工具检查规则加载：OpenAI Codex 检查仓库同目录或全局 `~/.codex/` 是否有覆盖性的 `AGENTS.override.md`；WorkBuddy / CodeBuddy 在规则面板确认 `.codebuddy/rules/project-standards.mdc` 处于启用状态（`alwaysApply: true`）；仍未命中时，在会话中手动要求 AI 先读取 `AGENTS.md`。

**客观门禁兜底（不靠口头保证）：**

```bash
git branch --show-current                                  # 确认输出 dev
.venv/bin/python -m unittest tests.test_repo_hygiene       # 快速校验规范卫生门禁
npm run check:all                                          # 提交前全量门禁
```

> 自动化守卫：`tests/test_repo_hygiene.py` 已接入 `npm run test:py` 与 GitHub CI，自动拦截根目录零散 `.py`、规则入口漂移、个人绝对路径硬编码以及 `.env.example` 泄漏风险。

## 3. PR 描述与 Commit 约定

- **Commit Message**：推荐 Conventional Commits（如 `feat(network): ...`、`fix(ops): ...`、`refactor(scheduler): ...`、`docs(collab): ...`），一次 commit 聚焦一个逻辑闭环。
- **过程明细写在 PR / Commit**：逐次变更摘要、改动文件清单、审核重点、测试结果以及「是否 user-facing / 是否需要服务器切配置」一律写在 PR Description 中，**不要**追加到 `README.md` 文末。

## 4. 凭据与安全隔离

- 敏感凭据（`ESPN_SWID`、`ESPN_S2`、`EDGEONE_API_TOKEN`、`JFFL_OPS_TOKEN`）**只能**存于进程环境变量、服务器 `/etc/jffl/env.d/*.env`（权限 `640`）或被 `.gitignore` 排除的根目录 `.env`。
- **严禁**将真实 Cookie、Token、公网服务器敏感信息或个人绝对路径提交至 Git 或写入前端静态产物。
- 提交前如新增了环境变量名，仅在 `.env.example` 登记空键名或占位说明。

## 5. 服务器日常运维速查

PR 合入 `prod` 后不会自动重启线上服务，需 SSH 登录服务器按需执行；完整的四轨自动调度、代码与数据分离保障、`/ops/` 监控及海外出口代理隧道手册见 [docs/OPS.md](docs/OPS.md)。

```bash
# 查看状态（支持 --tz <IANA> 或 shell TZ=... 自动换算日志与时间戳）
bash /srv/jffl/scripts/ops/status.sh --tz Asia/Shanghai
bash /srv/jffl/scripts/ops/status.sh --watch 3

# 发布 prod / dev
sudo bash /srv/jffl/scripts/ops/deploy-prod.sh
sudo bash /srv/jffl/scripts/ops/deploy-dev.sh

# 手动触发一次全盟同步
sudo bash /srv/jffl/scripts/ops/sync-now.sh

# 查看近 24h 全站出站网络路由统计
sudo -u jffl -H env PYTHONPATH=/srv/jffl/.live-release /srv/jffl/.venv/bin/python \
  -m src.cli logs --root /srv/jffl/.live-release --network --hours 24 --by-hour
```

## 6. 仓库权限说明

GitHub 仓库级最高协作者权限为 **Admin**（代码、PR、Issue、分支保护、邀请协作者；仅低于 Owner）。如需调整协作者权限，在仓库 **Settings → Collaborators and teams** 中管理，并为 `prod` 分支开启 PR 审查与 CI 状态检查保护。
