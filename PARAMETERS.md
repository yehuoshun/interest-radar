# 兴趣雷达 · 参数目录（PARAMETERS）

> 参照 SurfCore-Life COVERAGE/PARAMETER-AUDIT 的治理思路整理（2026-11-02）。
> 目的：把雷达所有「可调的行为杠杆」列清楚——**归谁管、怎么生效、代码里到底有没有接线**。
> 权威口径：`charter.md` 为准；本文件是「参数地图」，两个运行时文件是唯一真值：
> - 运行配置：`state/config.json`（本文件不复制运行值，敏感项见该文件）
> - 规则口径：`state/charter.md` + 本仓库 `SKILL.md`

## 状态徽标

| 徽标 | 含义 |
|---|---|
| ✅ 已接线 | 代码确实读取（给出读取点），改 config 立即生效 |
| 📐 模型规则 | 不在代码里，真值在 SKILL.md/charter 文本，由模型执行 |
| ⚠️ 漂移 | 文档口径与实现/其他文档不一致，可能影响真实行为 |
| 💤 死配置 | config 里有键但全代码零引用，没人读 = 改了也白改 |
| 🔒 只读 | 代码常量或平台侧，不可配 |

## 权限分层（对齐 SurfCore-Life 的「自主/审批/只读」）

| 层级 | 谁 | 可动什么 |
|---|---|---|
| 维护者 | 老板 | 一切（含敏感项：频控上限、开关、白名单） |
| Agent 提议 | 我（爱莉希雅） | 可提议，**敏感项改动必须先经老板确认**；涉及账号安全/预算的默认不主动动 |
| 自动保护 | 代码 | 连续 3 次失败自动关闸、熔断、写冷却——不需要人管 |

---

## 总览（按生活场景分组）

| 组 | 参数数 | 已接线 | 模型规则 | 漂移 | 死配置 |
|---|---|---|---|---|---|
| A 平台互动（@ 主号推荐） | 9 | 4 | 1 | 2 | 2 |
| B 预算与阈值 | 9 | 0 | 4 | 1 | 4 |
| C 写操作闸（动态/私信/评论） | 14 | 14 | 0 | 0 | 0 |
| D 陌生人草稿审批 | 5 | 5 | 0 | 0 | 0 |
| E 评论区快筛 | 4 | 4 | 0 | 0 | 0 |
| F 调度与触发 | 4 | 3 | 1 | 0 | 0 |
| G 请求层（常量） | 4 | 4 | 0 | 0 | 0 |

**结论先行：38 个「生活中的」参数里，真正的死配置/漂移集中在 A、B 两组（共 9 处），C/D/E 三个安全相关组全部接线良好——安全闸比行为参数健康。** 详见下文明细与「问题清单」。

---

## A 组 · 平台互动（@ 主号推荐）— config `mention`

| 参数 | 运行值 | 权限 | 生效方式 | 状态 |
|---|---|---|---|---|
| `enabled` | true | 维护者/自动关闸 | 热加载 · 闸① | ✅ 接线（comment.py:49） |
| `name` / `mid` | 主号 | 维护者 | 热加载 · 闸① / notify | ✅ 接线（comment.py:48、notify.py:82） |
| `per_round` | 2 | 维护者 | —— | ⚠️ 漂移：**代码闸没读它**（comment.py:63-74 只读 per_hour/per_day），改它不生效；11-13 与 `per_hour` 一起从 1 放到 2，只为文档口径一致 |
| `per_hour` | 0 | 维护者 | 热加载 · 闸⑥ | ✅ 接线（comment.py:64）——**实际生效项**；11-13 12:02 由 1→2（`chg-20261113-120250-b0414b`），同日 17:43 老板「其实限制可以去掉」→ **2→0（0 = 不限）**（`chg-20261113-174410-8d86d1`） |
| `per_day` | 0 | 维护者 | 热加载 · 闸⑥ | ✅ 接线（comment.py:64） |
| `min_score` | 0 | 维护者 | —— | 💤 死配置：全代码+tests 零引用；**11-13 老板「不要设定阈值」→ 17→0（`chg-20261113-131457-3c5bcb`）**，两个分数闸（它和 `budget.min_total_score`）一起作废，判断交回模型 |
| `template` | 兜底文案 | 维护者 | —— | 💤 死配置：2026-12-12 起连硬编码兜底都删了（@ 必须显式 `--text`，没正文直接拒发），template 更不会被读 |
| `forbid` | 敏感词表 | 维护者 | 热加载 · 闸⑤ | ✅ 接线（comment.py:86） |
| 正文 ≤150 字 + 必须含 @ | —— | 代码 | 闸④ | ✅ 接线（comment.py:83-84，代码常量 🔒） |

## B 组 · 预算与阈值 — config `budget` + 打分规则

| 参数 | 运行值 | 权限 | 生效方式 | 状态 |
|---|---|---|---|---|
| `budget.max_subtitles_per_round` | — | 维护者 | —— | 🗑️ **B2 已删（2026-11-02）**：10-27 老板拍板「每轮字幕不限」后一直是死键，直接清除；历史注释保留在 config `_subtitle_note` |
| `budget.max_push_per_round` | 1 | 维护者 | —— | 🗑️ **已作废（2026-11-14 值班口径）**：不再「推送候选」，每巡在对话里按固定骨架汇报；config 里这个键没人读 |
| `budget.min_total_score` | 0 | 维护者 | —— | ✅ **B2 已接线（2026-11-02）**：`comment --score < 它` 会被代码拒发（硬闸）；**11-13 老板「不要设定阈值」→ 14→0（`chg-20261113-131457-7c6c78`）**，闸还在但等于不卡分 |
| 一巡只读一条（feed 12 条挑 1） | —— | 模型规则 | 📐 | SKILL.md「一轮流程」第 5 步；11-13 19:54 老板「不是有规定一次看一条视频吗」 |
| 已赞跳过（`liked --bv`） | —— | 平台状态 | ✅ 接线 | browse.py `cmd_liked`（2026-11-14）；只查候选 1–2 条，不逐条查整屏 |
| 不扫 `seen.md` 判已读 | —— | 模型规则 | 📐 | SKILL.md 一轮流程第 4 步；`seen.md` 只做 @ 去重（`reply` 自写） |
| 搜索默认 `--days 7 --order pubdate` | —— | CLI 默认 | 🔒 只读 | browse.py 参数默认（手动 `search` 用，值班流程不用） |
| 推送 0-3 条 / 四维打分 / 候选 ≤8 | —— | 已作废 | —— | 2026-11-13 起一巡一条、不设分数阈值、不设条数配额（老板「不要设定阈值」） |

## C 组 · 写操作闸（动态/私信/评论）— config `write`

**全部 ✅ 已接线**（安全闸最健康的一组）：

| 参数 | 运行值 | 读取点 |
|---|---|---|
| `write.cooldown_sec` | 60 | 所有写操作（评论/@/动态/私信/点赞）都过 `gates._write_cooldown`；调用方用 `gates.write_gap` 读它 |
| `write.cooldown_jitter_sec` | 0 | 同上：实际间隔在 `[cooldown_sec, cooldown_sec + jitter]` 里随机掷（0 = 固定间隔，旧行为） |
| `write.dynamic.enabled / per_hour / per_day / forbid` | true / 0 / 3 / 词表 | dynamic.py:27、gates.py:79 |
| `write.message.enabled / per_hour / per_day / allow_mid / forbid` | true / 0 / 5 / [主号] / 词表 | gates.py:79、notify.py（白名单硬闸） |
| `write.comment.enabled / per_hour / per_day / same_video_once / forbid` | true / **1** / **10** / true / 词表 | gates.py:146-151（闸⑤）、comment.py（per_hour 11-13 由 3 收到 1、17:43 再归零 = 不限：老板「其实限制可以去掉」；**11-16 12:24 老板「降低写评论的频率」→ per_hour 0→1、per_day 0→10**，账本 chg-20261116-122456-74d8f3 / chg-20261116-122456-f7e0ec） |
| `write.like.enabled / per_hour / per_day / same_video_once / forbid` | true / 0 / **60** / true / 词表 | gates.py:146、like.py（per_hour 11-13 由 6 收到 2、17:43 再归零 = 不限：老板「其实限制可以去掉」；**11-18 per_day 0→60 当熔断**：老板「明显不对劲就停」，实测日均峰值 32 次/天，60 留 2 倍余量，正常巡更永不触发） |
| 动态/私信 ≤200 字、评论 ≤200 字 | —— | 代码常量 🔒 |

## D 组 · 陌生人草稿审批 — config `draft`（全部 ✅）

`enabled`(true) / `per_12h`(1) / `per_24h`(2) / `reply_interval_days`(30) / `forbid` —— 读取点 draft.py:61-73、131-148。24h 未审批自动作废、同人 30 天只回一次。

## E 组 · 评论区快筛 — config `comment_check`（全部 ✅）

`num`(10) / `warn_ratio`(0.3) / `name_keywords` / `ai_patterns` —— 读取点 comment.py:191-195、draft.py:66。只提示不拦截。

## F 组 · 调度与触发 — config `schedule` + DSH 定时任务

| 参数 | 运行值 | 生效方式 | 状态 |
|---|---|---|---|
| `schedule.mode` / `rrule` | plan / **一次性** `DTSTART;TZID=Asia/Shanghai:<wake>` + `RRULE:FREQ=DAILY;COUNT=1`（**节奏只有一条**：上一次观看结束 + 1–3 分钟 = 下一次观看开始，`scripts/plan.py next` 按这条算；11-13 老板否掉了我拍的 50–120 分钟）；`scripts/schedule.py` 的 all / night / valley / `--every-minutes N` 仅备用 | 维护者 | 文档层 | ⚠️ 模型层：rrule 只决定何时醒，醒来干什么写在 prompt 里 |
| 触发时刻 | 收尾打卡 + 1–3 分钟（收尾 = 开门 + 看片时长） | `plan.py next` → `wake_rrule()`（一次性闹钟，不贴整点） | ✅ 接线（外部） |
| 看片计时 | 视频时长，**最多按 600 秒计** | `radar.py jitter --watch <秒> --sleep`（`kind=watch`；11-13 17:07 老板「是视频时长 + 一到十分钟」；11-15 18:00「视频时长最大计算 10 分钟」→ `WATCH_CAP_SEC=600`，原片长记 `raw_sec`） | ✅ 接线（外部） |
| 看完一条后的歇息 | 1–3 分钟 | `radar.py jitter --min-min 1 --max-min 3 --rest`（均匀分布；`plan.py` 的醒点也用它） | ✅ 接线（外部） |
| 两次巡检之间的歇息 | 1–3 分钟 | 由 `plan.py next` 直接算进下一次醒点（「收尾 + 1–3 分钟」）；单独留账用 `radar.py jitter --min-min 1 --max-min 3 --rest`（均匀分布，别 `--sleep`） | ✅ 接线（外部） |
| 收尾打卡 | 即时 | `radar.py jitter --close`（`kind=close`；`plan.py gate` 的巡更间隔从这一刻算） | ✅ 接线（外部） |
| 随机分钟（备选） | 2–58，每巡重掷 | `schedule.py --random-minute`（`pick_minute()`；当前口径不用，代码保留） | ⚪ 未启用 |
| 跑一轮的间隔（分钟） | 10 | `schedule.py --every-minutes`（`FREQ=MINUTELY;INTERVAL=N`，无 BY 部件） | ✅ 接线（外部） |
| 谷时口径（valley） | 工作日 9-12/14-18 高峰 | 📐 注释口径 | 📐 |

## G 组 · 请求层（代码常量，🔒 不可配）

退避 1.5s→60s cap · 429 尊重 Retry-After（≤5min）· -412/风控立即 die · 连续 3 败熔断本轮 —— client.py 写死，行为见 SKILL.md「请求层退避」节。

---

## 🚨 本次审计发现的问题清单（2026-11-02）

> **状态更新（同日 B 组落地后）**：（1）`radar.py verify-params` 参数采用对账已上线——
> 下表问题 1/2（drift）和 3/4/5/6（not-consumed）每次运行动态自检，conflict 才让退出码非零（可挂到定时任务做告警位）。
> （2）**B1/B2（2026-11-02）已处置 #3 与 #4 中的 `min_total_score`**：敏感参数加审批闸（`config propose/approve`）、
> `min_total_score` 接线为 `comment --score` 硬闸、`max_subtitles_per_round` 死键已删。
> （3）**口径裁决（11-02 老板拍板 AA）**：#1 统一「每轮 @ ≤1」（10-27）；#2 语义分层（@ ≤1 / 汇报候选 0-3）并加注；
> 模板 `max_push_per_round` 3→1 对齐；**cron 每时轮 prompt 的「每轮最多 3 条字幕」已修**（#7：10-27 的「字幕不限」此前 6 天从未生效，现已改「每轮不限（10-27 拍板）」）。
> 剩余处置（min_score 幽灵值是否下放硬闸）已由老板 11-13「不要设定阈值」作废：两个分数闸都归零，不再下放。
>
> （4）**11-07 老板拍板（治超时）**：单轮字幕上限从「不限」改回「每轮 ≤5 条」（+ 抽帧 ≤2、整轮 12 分钟内收尾）；cron `60d88f54` 超时 900s→1800s（单轮常跑到 14 分钟贴 900s 顶，11-07 连续 3 轮超时）。四处同步：charter.md / SKILL.md / state/config.json `_subtitle_note` / cron prompt；`budget.max_subtitles_per_round` 仍为已删死键（不恢复），上限只在文档/prompt 层约束模型。

按影响排序，**前两条是真实行为级问题，其余是卫生问题**：

| # | 级别 | 问题 | 影响 |
|---|---|---|---|
| 1 | ✅ 已处置 | charter.md 39 行「每轮条数不限」（10-15 口径）vs SKILL.md 126「每轮 ≤1」（10-27 口径）**互斥，而 charter 是「以它为准」** | **11-02 老板拍板 AA：统一 10-27 口径（每轮 ≤1）**，charter:39-40 已改写同步；SKILL.md/config/cron 本就是 10-27 → 四处统一 |
| 2 | ✅ 已澄清 | `max_push_per_round=1` 但 SKILL.md 说「只推 0-3 条」——**审计时误判：两处「推送」语义不同** | **11-02 老板拍板 AA：语义分层**——config `max_push` = @ 主号 ≤1（10-27 `_push_note`）；SKILL.md:84 / charter:24「0-3 条」= 汇报候选清单（≠ @）。两处已加注防再漂；模板 `max_push_per_round` 3→1 对齐（此前模板与真实 config 漂移） |
| 3 | 💤 卫生 | `budget.*` 三键一度全零引用 —— **目前已处置 2/3（B2）**：`max_subtitles_per_round` 已删；`min_total_score` 已接线为 `comment --score` 硬闸；剩 `max_push_per_round`（=1 vs SKILL.md 0-3）随 #2 一起裁 | 曾误导维护者；现 #2 待裁期间该键改写无效 |
| 4 | 💤 卫生 | `mention.min_score=17` 幽灵值：SKILL.md 只写「≥ min_score」不写数值，**没有任何执行者知道 17** | @ 阈值实际退化到 14 |
| 5 | 💤 卫生 | `mention.template` 死配置（2026-12-12 起 @ 必须显式 `--text`，连兜底文案都没了） | 改模板不生效 |
| 6 | ⚠️ 语义 | `mention.per_round` 未入代码闸（真正生效的是 per_hour） | 改 per_round 无效；11-13 17:43 起 `per_hour=0`，@ 已不再有条数上限，只剩写冷却 + 同一视频一次 |

**处置进度（B1/B2 + 口径裁决已执行部分，2026-11-02）**
- ✅ **B2 已做**：`max_subtitles_per_round` 键已删（config+模板）；`min_total_score` 接线为 `comment --score` 硬闸（低于它 code 拒发，exit 14）；verify-params 文案同步
- ✅ **B1 已做**：敏感参数审批闸（`config propose/approve/reject`，26 键清单；11-18 补 `budget.min_total_score` —— B2 硬闸阈值不该无批准可改）
- ✅ **口径 AA 裁决已做（11-02）**：① #1 统一 10-27「每轮 @ ≤1」（charter:39-40 已同步）② #2 语义分层 + 加注（SKILL.md:84 / charter:24）③ 模板 `max_push_per_round` 3→1 ④ #7 cron prompt「最多 3 条字幕」→「每轮不限」——四改点到：charter / SKILL.md / 模板 / cron job 60d88f54
- ⏳ 待老板定：**#4 `min_score=17` 幽灵值是否也下放为代码硬闸**（参考 min_total_score 的做法）；#5/#6 死配置清理（template / per_round 键）

---

## 操作手册（怎么改、怎么验）

1. **改 config 参数** → 一律走 `radar.py config set <段.键> <值> [--yes]`（A3，2026-11-02）：**默认干跑**（打印 before→after，不写）；`--yes` 才写，**写前自动备份**（`config.json.bak-<ts>-<rand>`，保留最近 10 份）、写后重读校验；改错了 `config restore --list` 找备份 → `config restore <备份名> --yes` 一键还原（还原前会把当前值再备份一份，反悔可回）。敏感项（开关/白名单/频控）与死配置/漂移会显式提醒。`rate` 改 @ 频控同样自动备份。**一个意图改多项**用 `config set-many <段.键=值> <段.键=值> … [--yes]`：只备份 1 份、一次原子写、逐项入账本（单条 `config set` 每条各备份一份，改 9 项就吃掉 9 个撤销槽 —— 11-14 那次正是如此）。备份轮转按**文件名里的时间戳**排（`shutil.copy2` 会把被备份配置的 mtime 带过来，用 mtime 判断先后会排错）。**每次变更自动写入参数变更账本**（A4，`state/param-history.jsonl`：谁/何时/为何改、前后值；restore 记回滚行与实际变动的参数）；顺手 `--reason "为什么改"`，事后 `config log` 看时间线、`config observe <变更id> --note "效果如何"` 补观察——**reason/观察只记人明说的，不编造**。热加载，下一轮立即生效。敏感项（频控/开关/白名单）改完**必须告诉我**，涉及账号安全的改动最好等我确认。
2. **改模型规则**（阈值/条数/流程）→ 改 `SKILL.md` + `charter.md` **两处一起**（本文件揭示：单改一处必漂移）。charter 是最终口径。
3. **改调度** → `scripts/schedule.py`（all / valley / `--every-minutes N`）打印 rrule + prompt，再用 DSH 的 `schedule_create` 建/改任务；`config.json` 的 `schedule` 段只是记录，不是权威。
4. **验证**：
   - `python scripts/radar.py verify-params` — **参数采用对账**（A2，2026-11-02）：config 保存值 vs 真实账本/日报逐项对账，五档判定（✅ adopted / ⏳ pending / ❌ conflict / ⚠️ drift / 💤 not-consumed）；**conflict>0 → exit 3**（可直接挂到定时任务做告警位，平时静默、漂移/冲突才开口）。`--json` 给脚本用
   - `python scripts/radar.py rate` — 看 @ 频控用量与参数
   - `radar.py mention --bv <BV> --dry-run`（默认干跑）— 验闸与文案
   - `cd scripts && python -m unittest discover tests -v` — 全量用例回归（零网络；数量见 `AGENTS.md`）
5. **审计口径**：本文件每次改参数后顺手核一遍「接线/漂移」列，保持地图与代码同步。

---

*生成方式：2026-11-02 对 `bili_radar/*.py` 全量 grep 读取点（`read_config`/`cfg.get` 溯源）+ SKILL.md/charter.md 口径比对。行号以当日 commit 7a1d9b7 为准。*
