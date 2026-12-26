# ESPN NFL 个人范特西（Fantasy）本地情报站 · 参考架构与接口契约

> **这份文档用来干什么？**
> 这是一份 **100% 聚焦 ESPN Fantasy NFL**（支持 Standard / PPR / Half-PPR / IDP）的个人本地分析系统架构蓝图。
> 你可以直接把这份文档交给任意你喜欢的 AI 编程工具（ChatGPT / Claude / Gemini / Cursor 等），让它在你自己的电脑上从零搭建一套专属的本地情报网页。
>
> **这套系统的本质：自己压缩一套数据，划定范围给 AI 选，彻底“去幻觉”**
> 如果直接向通用 AI 提问“我本周该捡谁、裁谁、上谁首发”，AI 往往会凭过时记忆产生严重幻觉——把早已转会或被对手签走的球员当成自由人、搞错实时伤病和轮休周、套用错误的计分规则。
> 这套系统的本质，就是**把动辄几 MB 的原始 ESPN NFL 联赛数据提前“压缩”成一份干净、准确、高信噪比的事实底座，并让 AI 严格在指定的候选范围与真实数据里做选择**。对外**最推荐的输出形式是 Markdown（`.md`）**——相比原始 JSON、网页截图或带样式的 HTML，`.md` 体积精炼、表格结构清晰、所有主流 AI 都原生理解。把输出的 `.md` 直接作为上下文发给**任意**你喜欢的 AI，就能从根源上避免幻觉。
>
> **核心约定：接口定死，算法留白**
> AI 从零写代码最容易跑偏的地方，是把“拉取 ESPN 数据”“清洗杂乱字段”“量化打分”和“画网页”全部搅成一锅粥。
> 因此本文**明确约定好每一层的输入/输出接口**，保证系统结构稳固；而所有**具体评分公式、权重参数、建队偏好**全部留成独立插槽，由每位经理按自己的思路自由调试。

---

## 一、 四条极简原则（为什么这样设计？）

1. **纯本地运行，免数据库、免登录（Windows / macOS / Linux 通用）**
   一切跑在自己电脑上（`localhost`）。后台计算结果直接存成本地 `.json` / `.md` / `.png` 文件，网页直接读取展示——**不用装数据库，也不用折腾账号和服务器**。Windows 用户可直接用 PowerShell 运行，或让 AI 顺手生成一个双击启动的 `.bat` 脚本。
2. **单向分层，防火墙隔离脏数据**
   ESPN 原始接口返回的数据非常嵌套且反直觉。系统强制用一层 `Parser` 把原始 JSON 洗成统一、干净的“标准对象”，后续所有算法和页面**只认标准对象，不碰原始 JSON**。
3. **快照先行，调参秒级重算**
   拉下来的 ESPN 原始数据自动存成本地快照（`output/raw/`）。后续你和 AI 反复修改算法权重、调试网页排版时，直接读本地快照离线重跑，**几秒出结果，不反复刷 ESPN 接口**。
4. **数据压缩 + 限定范围，首选 `.md` 帮 AI 去幻觉**
   这套系统的核心产出是一份被高密度“压缩”过的 Markdown（`.md`）战报，用截断线分成两半：上半部分是决策看板（适合在本地网页浏览或按需导出长图），下半部分附带全盟规则、各队完整名册、赛程/轮休对位与**限定好的分位置自由球员候选池**。需要深度分析时，把这份 `.md` 直接作为上下文丢给任意 AI，让它只在指定范围内挑选和推演，从源头杜绝幻觉。

---

## 二、 系统全景架构图

```mermaid
flowchart TD
    subgraph L1["1. ESPN NFL 数据源"]
        API_L["ESPN Fantasy API v3 (ffl) — 联赛规则 / 全盟名单 / 本周对阵 / 自由池 / 挂单"]
        API_P["ESPN NFL 公共接口 — 职业赛程与轮休周 / 伤病与预计复出日期"]
        OPT["可选进阶数据源 (选修) — 开源 Play-by-Play / 出场档数 / 盘口缓存"]
    end

    subgraph L2["2. 本地分析流水线 (严格单向依赖)"]
        direction TB
        C["Layer 1 · 采集层 (Client) — 带 Cookie 拉取 + 赛程与原始快照缓存"]
        P["Layer 2 · 清洗层 (Parser · NFL 专属) — ESPN 原始 JSON 转为 4 个标准对象"]
        E["Layer 3 · 算法评估层 (Evaluator · 个人自定义区) — 估值 / 预测 / 手铐 / 排兵 / 交易"]
        F["Layer 4 · 排版渲染层 (Formatter) — 输出个人战报 .md (看板 + AI 去幻觉底表)"]
        C --> P --> E --> F
    end

    subgraph L3["3. 本地文件存储 (output/ · 免数据库)"]
        RAW["output/raw/ — 联赛最新快照 JSON + 赛程缓存"]
        OUT["output/briefings/ — 个人战报 .md (主力输出) + 可选长图 PNG"]
        EXT["output/history/ & tools/ (可选) — 历史预测快照回测 / 交易对比"]
    end

    subgraph L4["4. 双消费出口 (人看网页 + AI 读 MD)"]
        BE["轻量本地后端 (如 Python FastAPI) — 只读产物 / 刷新子进程 / 可选交易试算"]
        FE["极简本地前端 — 战报阅读与目录导航 / 一键复制或下载 .md / 一键刷新"]
        LLM["任意 AI 对话助手 — 直接导入 .md 作为上下文，限定范围选人去幻觉"]
        BE <--> FE
        FE -.->|"复制 / 下载完整 .md"| LLM
    end

    API_L --> C
    API_P --> C
    OPT -.->|"按需扩展"| C

    C --> RAW
    F --> OUT
    F -.-> EXT

    RAW --> BE
    OUT --> BE
    OUT -.->|"直接作为上下文"| LLM
    EXT -.-> BE
    BE -.->|"点击刷新 → 隔离后台子进程"| C
```

---

## 三、 核心接口契约（防 AI 写跑偏的关键）

把下面 5 份接口约定发给 AI，无论你用 Python、Node.js 还是其他语言，AI 都能搭出边界清晰、好维护的纯 NFL 本地系统。

### 契约 1：采集层（`EspnClient`）—— 负责“把数据原样拿回来存好”

- **核心接口地址（纯 NFL `ffl`）**：
  - 联赛主接口：`https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{season}/segments/0/leagues/{league_id}`
  - 职业赛程与轮休接口：`https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl/seasons/{season}?view=proTeamSchedules_wl`
  - 官方伤病复出日期接口：`https://site.api.espn.com/apis/site/v2/sports/football/nfl/injuries`
- **认证方式（私人联赛必需）**：
  - 从本地 `.env` 读取 `ESPN_S2` 与 `SWID` 两个 Cookie（在浏览器登录 ESPN 后从开发者工具复制），**绝不写死在代码里**。
- **对外暴露的方法约定**：
  1. `fetch_league(views, scoring_period_id=None) -> RawLeagueJson`
     - 常用视图 `views`：`mTeam`, `mRoster`, `mSettings`, `mMatchupScore`, `mPlayerNews`, `mStandings`, `mPendingTransactions`（本人 Waiver 挂单）。
  2. `fetch_free_agents(slot_ids, limit) -> RawPlayerList`
     - 通过 `view=kona_player_info` 配合请求头 `X-Fantasy-Filter` 按位置槽位拉取自由球员/Waiver 池。
  3. `fetch_gamelogs(slot_ids, limit) -> RawPlayerList` *(可选，算趋势与稳定性时开启)*
     - 通过 `view=kona_playercard` 配合 `filterStatsForTopScoringPeriodIds` 拉取 W1~W18 完整逐周日志。
  4. `get_pro_schedules(cache_ttl_days=7) -> ProScheduleList`（带本地缓存，含各队轮休周 `bye_week`）
  5. `fetch_injury_return_dates() -> dict[player_id_or_name, "YYYY-MM-DD"]`
- **产物输出**：统一合并保存为本地快照 `output/raw/raw_nfl_{tag}.json`。

---

### 契约 2：清洗层（`Parser`）—— 负责“把 ESPN 脏数据翻译成人话”

**铁律**：专门维护一份 NFL `Parser`，把原始 JSON 清洗为以下 **4 个标准数据结构**（下游所有模块只能读这 4 个结构）：

| 标准对象 | 核心必含字段（示例） | 作用 |
| :--- | :--- | :--- |
| **`LeagueConfig`** | `season`, `league_name`, `scoring_rules`（穿透 `pointsOverrides` 后的 PPR/IDP/D/ST 计分规则）, `lineup_slot_counts`（首发/Bench/IR 容量）, `waiver_rules`, `my_team_id` | 让算法和 AI 准确掌握你的联赛规则，杜绝“套错计分”幻觉 |
| **`MatchupContext`** | `current_week`, `decision_week`, `my_opponent_id`, `standings[]`（战绩/种子/豁免顺位/官方季后赛概率）, `pro_team_schedule`（各队本周对手主客场与轮休周 `bye_week`） | 统一周次时间线、轮休周与对手赛程视图 |
| **`PlayerRecord`** | `player_id`, `name`, `pro_team`, `natural_position`（天然位置）, `eligible_slots[]`（合法槽位）, `owner_team_id`（0 为自由人）, `roster_slot`（当前所处 Starter/Bench/IR）, `claim_status`（FA 或 Waiver+解封日）, `injury_status`, `est_return_date`, `percent_owned`, `week_actual`, `week_proj`, `season_avg`, `ros_avg`, `weekly_gamelogs[]` | **全系统最核心的统一球员档案**，在册球员与自由球员结构完全一致 |
| **`TeamRoster`** | `team_id`, `team_name`, `abbrev`, `waiver_rank`, `players: list[PlayerRecord]`, `pending_claims[]` | 表达每支球队当前阵容、豁免顺位与挂单队列 |

---

### 契约 3：⚡ 算法评估层（`Evaluator`）—— 你的私人策略插槽

这一层**只接收契约 2 的 4 个标准对象 + 你自己的参数配置文件（如 `strategy_config.json / yaml`）**，严禁直接发网络请求，也不负责拼文字排版。你可以先让 AI 写一版最简单的基础逻辑跑通，之后随时反复魔改：

| 插件接口 | 标准输入 | 标准输出（供排版层消费） | 你可以自由调校的内容（留白区） |
| :--- | :--- | :--- | :--- |
| **`ValuationEvaluator`**（球员估值引擎） | 全盟 + 自由池 `list[PlayerRecord]` + `LeagueConfig` + 个人参数 | 为每位球员附上：`score`（综合价值分）、`pos_rank`（位置/大盘排名）、`tier`（梯队） | 长期底盘（ROS/赛季均分）、当周预测、机会量、稳定性各自权重；是否区分进攻弹性池（RB/WR/TE）与 IDP 防守池 |
| **`MatchupEvaluator`**（本周对阵与胜率推演） | 双方 `TeamRoster` + `MatchupContext` | 已开赛实战 + 未开赛预测总分、分位置/单元对比、可选胜率/分差趋势 | 伤病与轮休周怎么处理、是否引入单场波动与蒙特卡洛模拟 |
| **`ActionEvaluator`**（决策雷达引擎） | 我方 `TeamRoster` + 估值后的自由池 + `MatchupContext` | 1. 裁员/流动性风险池；2. 分位置自由市场精选天梯；3. 伤停手铐/替补雷达；4. 首发 / `FLEX` / `DP` 排兵建议 | 裁员安全阈值、流签偏好（流 QB/K/D/ST 还是囤 RB/WR 手铐）、伤停继承筛选标准 |
| **`TradeEvaluator`**（交易模拟器，可选） | 筹码 A 球员列表 + 筹码 B 球员列表 + 全盟 `TeamRoster` | 双方账面对比、名额平权后的净价值变化、各位置短板前后对比 | 更看重“总资产价值”还是“首发位升级幅度”、多换一时对腾出名额的折价方式 |

---

### 契约 4：排版与存储层（`Formatter`）—— 以压缩 `.md` 作为给任意 AI 的最佳上下文

- **为什么首选压缩后的 Markdown（`.md`）给 AI？**
  - **高密度压缩，省 Token**：把原始几 MB 的嵌套 JSON 压缩提纯为高信噪比表格，无 HTML 标签噪音，完整战报轻松塞进上下文。
  - **划定候选范围，避免胡编**：把可用自由球员、我方持仓、对手名册与联赛硬规则全部收束在同一份 `.md` 里，明确让 AI **只从这份指定范围中做选择**，彻底告别“推荐买不到的人”或编造数据。
  - **不丢字 · 全平台通用**：相比截图不丢字、不错行，ChatGPT、Claude、Gemini、DeepSeek、Cursor 等任意 AI 都原生精通 Markdown 表格与层级结构。
  - **单一职责**：Formatter 只做数据到文本的压缩转换，禁止在 Formatter 里偷偷算分或写业务公式。
- **推荐的个人战报结构（`output/briefings/nfl_{tag}.md`）**：
  - **前半部分（人类快速决策区）**：
    1. 联赛核心规则摘要（阵容容量、PPR/IDP 规则要点、IR 硬约束、豁免顺位——先给 AI 锚定边界）
    2. 本周对阵概览与官方积分/季后赛形势
    3. 我方阵容体检（开球时间/对手主客场/轮休、伤病状态、裁员风险与 `FLEX`/`DP` 弹性槽建议）
    4. 伤停手铐雷达与挂单队列检查
    5. 分位置自由市场精选天梯
  - **截断标记 `<!-- CUT_OFF -->`**
  - **后半部分（AI 去幻觉事实底表，按需展开）**：
    - 全联盟对手完整名册、球队赛程与对位表、限定好的分位置自由球员候选矩阵（含真实归属、`[FA]`/`[WAIVER]` 状态、伤病复出日）。
    - *核心用法*：平时网页只看前半部分保持清爽；遇到纠结的换人、流签或交易时，**一键复制/下载完整 `.md` 作为上下文喂给任意 AI，并要求它只从给定范围里选人**，彻底避免幻觉。
- **可选 PNG 长图**：如果习惯在手机相册里翻看，可用无头浏览器（如 Playwright）把截断线前的 Markdown 渲染为高清 PNG，但**给 AI 分析时始终优先传 `.md`**。

---

### 契约 5：本地 Web 接口层（`Local Web API`）—— 极简前后端解耦

本地 Web 服务只需暴露极少数接口（绑定 `127.0.0.1`，无需登录鉴权）：

| 接口 | 用途 | 关键说明 |
| :--- | :--- | :--- |
| `GET /` | 返回单页应用主界面 | 展示你的战报列表、阅读区、目录跳转和顶部操作栏 |
| `GET /api/briefings` | 列出本地已生成的战报清单 | 扫描 `output/briefings/`，返回联赛名、更新时间、文件大小 |
| `GET /api/briefings/{tag}?full=false` | 读取指定战报的 Markdown 与目录 TOC | `full=false` 只返回截断线前的核心看板，`full=true` 返回含 AI 附表的全文 |
| `GET /api/briefings/{tag}/download` | 下载原始 `.md`（或可选 `.png`） | 方便一键保存或直接把 `.md` 拖进任意 AI 对话窗口作为上下文 |
| `POST /api/refresh/start` & `GET /api/refresh/status` | **网页一键拉取更新** | 后台启动独立子进程执行流水线（加单任务锁防止重复点击），前端轮询进度与日志尾部，跑完自动释放内存 |
| `POST /api/trade/evaluate` *(可选)* | 交互式交易试算 | 直接读 `output/raw/` 本地快照做即时计算，毫秒级返回结果 |

---

## 四、 ESPN NFL 实战避坑清单（写代码前先告诉 AI）

以下是对接 ESPN Fantasy NFL API 时新手和 AI 最常踩的 6 个大坑，建议原封不动附在给 AI 的需求里：

1. **头号大坑：严格区分“天然位置 (`defaultPositionId`)”、“当前槽位 (`lineupSlotId`)”与“可用槽位 (`eligibleSlots`)”**
   - ESPN NFL 的“球员位置编号”和“阵容槽位编号”是**两套完全不同的映射表，且数字互相撞车**，AI 自己写极易写混导致全盘位置错乱：
     - **`defaultPositionId`（天然位置）**：`1=QB, 2=RB, 3=WR, 4=TE, 5=K, 8=DT, 9=DE, 10=LB, 11=CB, 12=S, 16=D/ST`
     - **`lineupSlotId`（当前槽位）**：`0=QB, 2=RB, 3=RB/WR, 4=WR, 5=WR/TE, 6=TE, 8=DT, 9=DE, 10=LB, 11=DL, 12=CB, 13=S, 14=DB, 15=DP, 16=D/ST, 17=K, 20=Bench, 21=IR, 23=FLEX`
     - 典型撞车：`4` 在天然位置里是 **`TE`**，在槽位里却是 **`WR`**；`11` 在天然位置里是 **`CB`**，在槽位里却是 **`DL`**！
   - **避坑铁律**：在 Parser 层建立独立的两张常量表；统计与位置归类看 `defaultPositionId`（IDP 盟按需将 `DT/DE` 归入 `DL`、`CB/S` 归入 `DB`），排兵与自由池过滤看 `eligibleSlots`，**绝不能把球员本周恰好待在 `FLEX / DP / Bench / IR` 的 `lineupSlotId` 误当成球员的真实位置**！
2. **自由球员池与完整逐周日志必须带 `X-Fantasy-Filter` 请求头**
   - 直接请求 `view=kona_player_info` 只会返回很少一部分球员；必须在 Header 里传入 JSON 格式的 `X-Fantasy-Filter` 指定 `filterSlotIds`、`filterStatus`（`FREEAGENT`/`WAIVERS`）和 `limit`，按位置分批拉取。
   - 若需要完整 W1~W18 逐周日志，需用 `view=kona_playercard` 并带上 `filterStatsForTopScoringPeriodIds`（常规 `mRoster` 接口往往只返最近 1 周统计）。
3. **计分规则别漏读 `pointsOverrides`**
   - 很多联赛的 PPR 接球加分、RB 冲球差异权重、IDP 或球队 `D/ST` 规则藏在 `scoringItems[].pointsOverrides` 里，顶层 `points` 字段可能显示为 `0`——只读 `points` 会误以为该项不计分。
4. **严格按四键过滤 `stats[]`，防跨年污染与“实战+预测”重复叠加**
   - 每条统计记录必须同时核对 `seasonId`（锁定目标赛季）、`statSourceId`（`0`=实战 / `1`=预测）、`statSplitTypeId`（`0`=赛季汇总/ROS，`1`=单周）、`scoringPeriodId`（周次 `1..18`）。
   - 已开赛/完赛场次只取实战分，未开赛才加预测分；同时结合 `bye_week` 处理轮休周（0 预测）。
5. **伤病预计复出日期不在主接口里（且 NFL 汇总表有截断）**
   - Fantasy 主接口只给 `OUT / IR / DOUBTFUL / QUESTIONABLE` 状态；需额外请求公共 `injuries` 接口解析 `details.returnDate`。由于该汇总接口对每队仅返前 25 条（含已康复球员），部分 `IR` 伤员可能被截断，可按需并发回退查询个体运动员接口补齐。
6. **把 `IR` 物理规则与 `proTeamId` 跳号写清楚**
   - **IR 规则写进 `.md` 头部**：仅 `OUT`/`IR` 可主动移入 `IR`；不能直接从自由市场签人进 `IR`；裁掉 `IR` 球员不会腾出活跃名单空位——显式写进 `.md` 可防止 AI 给出“ESPN 里点不出来”的操作建议。
   - **注意 NFL `proTeamId` 跳号**：ESPN 官方映射跳过 `31/32`（`BAL=33`, `HOU=34`），写缩写映射表时别按 1..32 连续编号！

---

## 五、 （选修 · 进阶探索）数据与算法怎么越做越全？

> **给新手的定心丸：你可以放心跳过本节！**
> 先用基础版跑通“拉数据 → 洗位置 → 出 `.md` → 喂给 AI”，就已经能解决 **80%** 的日常范特西决策痛点。
> 下面这些内容属于**可选项（选修）**，专供已经跑通基础版、**动手能力比较强**、想进一步深挖数据维度和打磨算法的朋友参考。

### A. 数据怎么越拿越全？（由浅入深三层路线）

#### 第一层 · 先挖透 ESPN 自带接口（0 额外数据源，性价比最高）
很多新手不知道，ESPN 返回的 JSON 里其实藏着大量网页首页没直接展示的实用字段：

| 字段路径 / 视图 | 含义说明 | 能用来做什么？ |
| :--- | :--- | :--- |
| `stats[].seasonId` | 赛季年份（如 `2026`） | 严格锁定当季，防止混入历史赛季旧均分 |
| `stats[].statSourceId` | `0` = 实际完赛统计，`1` = 官方预测 | 严格区分“真实得分”与“预测分”，防重复叠加 |
| `stats[].statSplitTypeId` | `0` = 赛季汇总 / 剩余赛季 (ROS)，`1` = 单周切片 | 同时拿到“长期底盘”“ROS 预期”和“当周实战/预测” |
| `stats[].scoringPeriodId` | NFL 周次编号（`1..18`） | 定位具体某一周的得分与预测，绘制逐周走势 |
| `stats[].appliedTotal` / `appliedAverage` | 按本盟规则换算后的总分 / 均分 | 直接拿到贴合自家 PPR/IDP 规则的得分，无需手算 |
| `stats[].stats` | 原始单项统计字典（码数/达阵/接球/靶向/擒抱/擒杀等） | 计算复合机会量、剔除达阵运气成分、做 IDP 纯擒抱评估 |
| `view=kona_playercard` | 完整逐周比赛日志（需配 `X-Fantasy-Filter`） | 弥补 `mRoster` 截断，计算近期趋势与波动率（稳定性） |
| `ownership.percentOwned` | 全平台拥有率百分比 | 识别冷门高潜力手铐/黑马，避免推荐无人看好的噪音 |
| `teams[].waiverRank` | 各队实时豁免顺位（`#1..#N`） | 评估本周挂单能否抢到人，指导顺位取舍 |
| `teams[].currentSimulationResults` | 官方季后赛晋级概率 (`playoffPct`) 与预测终局战绩 | 无需自己造仿真，直接透传官方出线形势 |
| `view=mPendingTransactions` | 我方正在排队的 Waiver Claim 挂单 | 让 AI 帮忙体检挂单顺序是否冲突、有没有漏裁错人 |
| `view=proTeamSchedules_wl` | 职业赛程表（对手主客场与轮休周 `bye_week`） | 自动识别本周谁轮休、谁客场背靠背、季后赛赛程好坏 |
| 公共 `injuries` → `details.returnDate` | 伤员预计复出日期（`YYYY-MM-DD`） | 配合季后赛起点过滤“季后赛前复出无望”的伤兵 |

*(小提示：ESPN 非 `D/ST` 球员的剩余赛季预测 `ROS` 场均 `appliedAverage` 偶有分母取整虚高的小 Bug，若发现 `ROS` 均分明显高于当周预测，可用 `appliedTotal / 真实剩余常规赛场次` 做一次兜底校验。)*

#### 第二层 · 接入免费开源 NFL 生态数据（可选进阶）
当 ESPN 的基础积分数据不够用时，可以选配开源 NFL Play-by-Play 生态（如 `nflverse` / `nfl_data_py` 及公开出场档数、盘口数据），补齐基础得分看不到的**“过程指标”**：
- **进攻端**：出场档数比例（Snap%）、靶向率（Target Share）、红区/门线触球、空气码数（Air Yards）、球队传跑倾向、对手防守效率（EPA）。
- **防守端（IDP）**：防守出场档数比例（Def Snap%）、对手进攻端疲软度与传跑偏向。
- **比赛环境**：盘口隐含得分（Vegas Implied Team Total）与让分盘（辅助判断 `QB / K / D/ST` 上限与垃圾时间剧本）。
- **工程铁律**：第三方扩展数据必须**离线预同步到本地只读缓存**（如 JSON / SQLite / DuckDB），主流程只读缓存、缺数据时无损回退——绝不让外部接口不稳定拖垮日常出报。

#### 第三层 · 非结构化赛前动态（人机边界分工）
赛前热身激活名单（`Questionable` 出战概率）、教练轮换表态、户外大风雪天气等实时资讯不适合强行塞进采集脚本。如果使用的 AI 支持联网，可在把 `.md` 喂给 AI 时明确划清界限：
> “**球队归属、联盟规则、硬数据一律以 `.md` 为准；仅允许联网补充今日赛前伤病激活状态与比赛日天气确认。**”

---

### B. 算法怎么从零起步、越调越准？（四条通用方法论）

1. **区分“机会/过程指标”与“结果/运气指标”，按位置看 VORP**
   - 触球数、靶向数、出场档数等机会指标稳定性高、更能预测下周；单周达阵和抄截波动极大。评估时尽量比较**同位置相对替补线的超额价值（VORP）**，把刚性位置（`QB / K / D/ST`）与弹性大盘池（`RB/WR/TE`、IDP `DL/LB/DB`）分开排。
2. **小样本防抖（长期先验 + 近期实测平滑）**
   - 开季前几周或球员刚爆发 1~2 场时，不要盲目追高杀低——按出场样本量把长期先验（如 `ROS` 预测/赛季底盘）与近期实测动态融合。
3. **把 AI 当成你的“量化建模导师”**
   - 不懂统计公式完全没关系：把自家联赛的 PPR/IDP 规则和你的偏好（稳健保底型 / 搏上限型 / 爱流签型）告诉 AI，让它提出 2~3 套可调模型思路并解释利弊，挑一套写进 `Evaluator` 先跑起来。
4. **用本地快照建极简“赛后复盘闭环”（告别拍脑袋调参）**
   - ESPN 不提供历史预测快照；每周赛前顺手把当周预测存进 `output/history/`，赛后拿真实得分对比误差（MAE）或排序相关性（如 Spearman ρ）。**有了真实历史当裁判，AI 才能帮你用数据迭代权重，而不是越改越偏。**

---

## 六、 新手用 AI 本地复现的四步节奏

建议按下面 4 个里程碑一步步让 AI 写，**每一步都能跑起来验收**，绝不一口吃成胖子（第五节的进阶功能可等跑稳后再按需加）：

1. **Step 1 · 跑通采集与清洗（拿到本地快照）**
   实现契约 1 和契约 2：连上你自己的 ESPN NFL 联赛，把原始数据存进 `output/raw/`，先核对所有球员的**位置分类、主队归属和伤病状态**完全准确。
2. **Step 2 · 输出第一版 `.md` 战报（核心 MVP，立刻给 AI 去幻觉）**
   实现契约 3（先用最简单的基础打分公式）和契约 4：离线读取本地快照，生成一份结构清晰的 `.md` 战报。*到这一步，你就可以直接把 `.md` 作为上下文喂给任意 AI，零幻觉地讨论本周阵容操作了！*
3. **Step 3 · 加上本地极简网页 + 一键刷新**
   实现契约 5：用浏览器打开 `http://127.0.0.1`，舒服地看表格、跳目录、点按钮自动刷新数据、一键复制/下载 `.md` 喂给 AI。
4. **Step 4 · 按需探索进阶数据与算法（选修）**
   保持其他层不动，参考第五节按个人兴趣在 `evaluators/` 里打磨评分权重、挂接 `nflverse` 过程指标缓存，或留存历史快照做赛后回测。

---

### 给 AI 的起手 Prompt 参考
> “请仔细阅读上面这份《ESPN NFL 个人范特西本地情报站 · 参考架构与接口契约》。我想在自己电脑上从零复现一套纯本地运行的 **NFL** 版本，最终以 **Markdown（`.md`）** 作为核心输出——方便直接把 `.md` 当作上下文喂给任意 AI，让它只从指定范围里选人、避免幻觉：
> - 赛制类型：**[Standard / PPR / Half-PPR / IDP]**
> - 操作系统：**[Windows / macOS / Linux]**
> - 偏好技术栈：**[例如 Python FastAPI + 原生 HTML/CSS/JS]**
>
> 请严格按照文档里的**五层接口契约**规划目录结构，把**所有评分权重与策略参数抽离到独立配置文件**，并确保跨平台兼容（读写 `.md`/`.json` 统一显式 `encoding="utf-8"`、路径用 `pathlib.Path`、子进程用 `sys.executable`，Windows 可顺手配一个 `.bat` 启动脚本）。同时避开第四节提到的 ESPN NFL 常见坑（尤其是 `defaultPositionId` 与 `lineupSlotId` 映射隔离、`pointsOverrides` 计分读取和 `stats[]` 四键过滤）。第五节的进阶数据暂时不用做。
> 我们先从 **Step 1（实现 Client 采集与 Parser 标准化清洗，输出本地快照并核对位置分类）** 开始，每完成一步再进入下一步。”
