# AGENT.md — interest-radar 代码图谱与索引

> **用途**：给 agent / 开发者用的**定位地图**。要改某个功能，先在这里查到「文件 → 函数 → 行号」，
> 不要全仓 grep。人读的说明书在 [`SKILL.md`](SKILL.md)，判据红线在 [`templates/charter.md`](templates/charter.md)，本文件只讲**代码在哪**。
>
> 快照：2026-11-13（HEAD `c3432bd`）。行号会漂，**改代码请顺手更新本文件**。

---

## 0. 30 秒上手

| 我想… | 去哪 |
|---|---|
| 跑命令 | `python scripts/radar.py <子命令>`（入口薄壳 `scripts/radar.py`） |
| 看一条命令怎么实现的 | 第 3 节「命令 → 函数」表 |
| 改一个功能 | 第 4 节「功能 → 代码位置」索引 |
| 改开关/阈值/频控 | 第 5 节「配置键」——注意 **运行态 config 在 `state/`，不在仓库** |
| 找运行时产生的文件 | 第 6 节「状态文件」 |
| 找 B站接口调用点 | 第 7 节「外部 API」 |
| 改代码前先看规矩 | 第 9 节「约定与坑」 |

**一句话架构**：`radar.py`（薄壳）→ `bili_radar/cli.py`（argparse 路由）→ 各**域模块** `cmd_*` 函数；
所有网络请求走 `client.py`，所有写操作闸走 `gates.py`，基础设施在 `core.py`。

---

## 1. 架构分层

```mermaid
graph TD
  A["scripts/radar.py<br/>薄壳 24 行"] --> B["bili_radar/cli.py<br/>argparse 路由 + 全量 re-export"]
  A2["scripts/frames.py<br/>薄壳 17 行"] --> M1["bili_radar/media/frames.py"]
  B --> C["core.py<br/>常量/路径/cookie/config/die"]
  B --> D["client.py<br/>退避/熔断/wbi/csrf/GET+POST"]
  B --> E["gates.py<br/>写冷却/频控/失败关闸/账本"]
  B --> F["域模块 cmd_*"]
  F --> C
  F --> D
  F --> E
  F --> G["browse / comment / draft / notify / dynamic / feedback"]
  M1 --> C
  M1 --> M2["media/mp4_sparse.py<br/>moov 解析 + 稀疏下载"]
  subgraph "零 __init__.py（隐式命名空间包）"
    C
    D
    E
    G
  end
```

**依赖方向**（硬规矩）：域模块只依赖 `core` / `client` / `gates`，**互相不 import**。
唯一例外：`draft.py` → `comment.post_reply`（复用发评论原语）。

---

## 2. 模块地图

`scripts/` 下（行数为 2026-11-19 快照；字幕折行 + 入口统一 UTF-8 那次核对过 core/browse/cli/各薄壳）：

| 文件 | 行数 | 职责 | 关键符号（起始行） |
|---|---|---|---|
| `radar.py` | 22 | CLI 薄壳：`sys.path` + `enable_utf8_stdout()` + `from bili_radar.cli import main` | `main` 在 cli.py |
| `frames.py` | 21 | 抽帧薄壳：`sys.path` + `enable_utf8_stdout()` → `bili_radar.media.frames.main` | — |
| `init.py` | 121 | 初始化 state/：建 out/frames、拷模板、写默认 config.json（写操作全关）、打印 cookie 路径 | `DEFAULT_CONFIG:27` `_copy_template:67` `main:79` |
| `bili_qr_login.py` | 183 | 扫码登录自救（纯标准库 urllib；`qrcode` 仅出图用，可选依赖） | `http_json:47` `follow:53` `cookies_dict:64` `main:68` `write_cookie:152` |
| `plan.py` | 155 | 下一次什么时候醒：`last_seen`（= 收尾打卡 / 看完那一刻）+ 1–10 分钟 → 一次性闹钟；`gate` 只防同一分钟重复触发（2026-11-13） | `TZ:32` `REST_MIN:34` `REST_MAX:35` `last_seen:39` `last_scan:61` `rest_min:66` `next_wake:82` `wake_rrule:92` `gate:98` `describe:121` `main:127` |
| `schedule.py` | 208 | 打印调度的 rrule + prompt（all / valley / night / `--every-minutes` / `--random-minute`）—— 替代 OpenClaw 版 `apply-cron.py`（已删） | `TZ:47` `HOURS:48` `DESC:54` `MINUTE_LO:62` `RANDOM_LEAD_MINUTES:64` `pick_minute:67` `next_start:78` `build_rrule:92` `INTERVAL_MODE_RE:101` `build_interval_rrule:110` `describe:122` `plan:129` `prompt_text:137` `save_state:144` `main:162` |
| `bili_radar/core.py` | 132 | 基建，零依赖 | `UA:31` `API:33` `REPO_ROOT:36` `COOKIE_NAME:38` `LEGACY_COOKIE:39` `die:47` `enable_utf8_stdout:52` `workspace_root:70` `state_dir:78` `ensure_state_dir:85` `cookie_candidates:91` `cookie_path:101` `load_cookie:111` `read_config:123` `clean:131` |
| `bili_radar/client.py` | 173 | 请求层 | `MIX:19` `_BACKOFF:25` `_retry_sleep:28` `_note_ok:33` `_note_fail:37` `get:43` `wbi_keys:92` `wbi_sign:100` `csrf_from_cookie:106` `post_json:111` `post_form:144` |
| `bili_radar/gates.py` | 363 | 写闸 | `note_failure:93` `write_log:111` `_write_cooldown:125` `_write_gate:171` `_write_fail:193` `_record_write:223` `_read_jsonl:238` `visibility_log:254` `record_visibility:259` `pending_visibility:268` `soft_block_count:301` `fuse_if_soft_blocked:307` `_alert:337` `mention_log:346` `_ago_h:359`；`write_gap:159`（按 config 算本轮间隔） |
| `bili_radar/cli.py` | 271 | argparse 路由 + re-export | `build_parser:49`（`main:262` 只做 parse + dispatch；各 `add_parser` 见 3 节） |
| `bili_radar/browse.py` | 280 | 浏览域（首页推荐流 `cmd_feed`、平台已赞 `cmd_liked`、字幕 `cmd_sub` + 字幕折行 `fold_text`） | `cmd_check:15` `cmd_search:31` `cmd_feed:70` `cmd_liked:111` `fetch_subtitle_text:122` `FOLD_CHARS:146` `_break_index:153` `fold_text:163` `_desc_fields:189` `cmd_desc:207` `cmd_sub:225` `cmd_seen:256` |
| `bili_radar/comment.py` | 420 | 评论域（最大） | `post_reply:21` `cmd_reply:40` `cmd_rate:143` `fetch_hot_comments:186` `cmd_comment_check:200` `cmd_comment:250` `anon_get:336` `visible_anon:351` `cmd_check_reply:378` `cmd_visibility_check:390` |
| `bili_radar/draft.py` | 184 | 草稿审核状态机 | `drafts_file:19` `load_drafts:23` `save_drafts:38` `cmd_draft:44` |
| `bili_radar/notify.py` | 198 | 通知 / 私信读写 | `cmd_msg:18` `cmd_dm:73` `cmd_notify:135` `radar_unread:198` |
| `bili_radar/dynamic.py` | 77 | 动态发/删 | `cmd_dynamic:15` `cmd_dynamic_del:59` |
| `bili_radar/like.py` | 61 | 点赞 / 取消赞（2026-11-13） | `cmd_like:23` |
| `bili_radar/jitter.py` | 120 | 巡更抖动 + 看片计时 + 串内歇息 + 收尾打卡（2026-11-13）：min=0 用三角分布（峰值 0），min>0 用均匀分布；`--watch <秒>` 把视频时长真的花掉（超 600 秒只按 600 计，原片长写 `raw_sec`）；记账 `state/jitter-log.jsonl` 带 `kind`（open/watch/rest/close） | `MAX_MIN:31` `MAX_WATCH_SEC:32` `WATCH_CAP_SEC:33` `KIND_OPEN:35` `KIND_WATCH:36` `KIND_REST:37` `KIND_CLOSE:38` `pick_delay:47` `log_delay:54` `fmt_watch:65` `log_watch:72` `cmd_jitter:84` |
| `bili_radar/feedback.py` | 138 | 反馈/统计/活跃度 | `cmd_feedback:12` `cmd_stats:43` `cmd_engagement:65` |
| `bili_radar/media/frames.py` | 365 | 抽帧流程 | `http_get_json:50` `wbi_keys:73` `wbi_sign:83` `video_info:89` `playurl:100` `subtitles:120` `fmt_ts:141` `extract_frame:146` `extract_frame_local:159` `download_video:171` `pick_points:203` `build_grid:216` `main:259` |
| `bili_radar/media/mp4_sparse.py` | 202 | moov 解析 + 稀疏下载 | `_fetch_range:20` `_parse_boxes:28` `_find_box:51` `_table:61` `_SparsePlan:78` `sparse_plan:145` `build_sparse:184` |

> ⚠️ `client.py` 的 docstring 里自称 `bili_client.py`，`cli.py` 顶部 docstring 里还写着旧文件名 `bili_client.py`/`frames.py`——**都是过期注释，别被带偏**。

---

## 3. 命令 → 处理函数 → 模块（CLI 索引）

`scripts/radar.py <cmd>`；登记点在 `bili_radar/cli.py:build_parser()`。

| 子命令 | cli.py 行 | 处理函数 | 实现在 |
|---|---|---|---|
| `check` | 53 | `cmd_check` | `browse.py:15` |
| `search` | 55 | `cmd_search` | `browse.py:31` |
| `sub`（`--max-chars` `--wrap` 折行宽度，0=不折） | 63 | `cmd_sub` | `browse.py:225`（折行 `fold_text` `browse.py:163`） |
| `seen` (check/add) | 68 | `cmd_seen` | `browse.py:173` |
| `reply`（@主号/楼中楼） | 82 | `cmd_reply` | `comment.py:40` |
| `feed`（首页推荐流，只读） | 80 | `cmd_feed` | `browse.py:70` |
| `liked`（平台侧是否已赞，只读） | 85 | `cmd_liked` | `browse.py:111` |
| `like`（点赞/取消赞） | 89 | `cmd_like` | `like.py:23` |
| `jitter`（巡更抖动 / 看片计时 / 串内歇息 / 收尾打卡） | 95 | `cmd_jitter` | `jitter.py:84`（`--watch <秒>` `--min-min` `--rest` `--close`） |
| `check-reply`（匿名可见性） | 118 | `cmd_check_reply` → `visible_anon`（结果写 `visibility-log.jsonl`） | `comment.py:374` |
| `visibility-check`（批量复查待验证的写操作） | 123 | `cmd_visibility_check` | `comment.py:386`（`--yes` 真查；`--grace-min` 默认 30；`--limit` 默认 5） |
| `rate`（看/改频控） | 132 | `cmd_rate` | `comment.py:143` |
| `feedback` | 138 | `cmd_feedback` | `feedback.py:12` |
| `draft` (new/list/approve/discard/stats) | 147 | `cmd_draft` | `draft.py:44` |
| `comment-check`（水军快筛） | 158 | `cmd_comment_check` | `comment.py:200` |
| `comment`（自发评论） | 163 | `cmd_comment` | `comment.py:250` |
| `dynamic`（发动态） | 170 | `cmd_dynamic` | `dynamic.py:15` |
| `dynamic-del`（删动态） | 175 | `cmd_dynamic_del` | `dynamic.py:59` |
| `msg`（发私信） | 180 | `cmd_msg` | `notify.py:18` |
| `dm`（读私信） | 186 | `cmd_dm` | `notify.py:73` |
| `notify`（@我/回复我） | 193 | `cmd_notify` | `notify.py:135` |
| `stats` | 197 | `cmd_stats` | `feedback.py:43` |
| `verify-params` | 199 | `cmd_verify_params` | `verify_params.py:214` |
| `config` (set/restore/log/observe/propose/approve/reject/proposals) | 203 | `cmd_cfg_*` | `cfg_tool.py:137` |
| `engagement`（活跃度） | 227 | `cmd_engagement` | `feedback.py:65` |

独立入口（非 radar.py）：`python scripts/frames.py --bv ...` → `media/frames.py:main`。

---

## 4. 功能 → 代码位置（改动索引）

| 想改的功能 | 主文件 | 具体符号 |
|---|---|---|
| **请求退避 / 熔断**（指数退避、429、-412 风控、连续 3 次熔断） | `client.py` | `_retry_sleep:28` `_note_fail:37` `get:43` `post_json:111` `post_form:144` |
| **wbi 签名 / csrf 提取** | `client.py` | `MIX:19` `wbi_keys:92` `wbi_sign:100` `csrf_from_cookie:106` |
| **写冷却**（两次写操作最短间隔，固定下限 + 可选随机加时） | `gates.py` | `_write_cooldown:125` `write_gap:159` |
| **通用写闸**（enabled + per_hour/per_day 频控） | `gates.py` | `_write_gate:171` |
| **连续失败自动关闸**（3 次 → 关 `write.<kind>.enabled` / `mention.enabled`） | `gates.py` `comment.py` | `_write_fail:193`；`note_failure:93`；调用点 `comment.py:107` `:322`、`dynamic.py:48`、`notify.py:64`、`draft.py:171` |
| **阿瓦隆软拦熔断**（code=0 但匿名不可见：复查账本 + 24h 内 3 次 → 关写开关 + `ALERTS.md`） | `gates.py` `comment.py` | `record_visibility:239` `pending_visibility:248` `soft_block_count:281` `fuse_if_soft_blocked:287` `_alert:317`；命令 `cmd_visibility_check` `comment.py:386` |
| **写账本**（`write-log.jsonl` / `mention-log.jsonl` / `visibility-log.jsonl`） | `gates.py` | `_record_write:223` `write_log:111` `mention_log:346` `visibility_log:254` `_ago_h:359` |
| **搜索**（wbi search/type，按天数/排序过滤） | `browse.py` | `cmd_search:31` |
| **字幕读取**（`player/wbi/v2` → 字幕 CDN） | `browse.py` | `fetch_subtitle_text:122` |
| **字幕可信度校验**（语速 3~15 字/秒、两次不一致则判不可信） | `browse.py` | `cmd_sub:146` |
| **seen 账本**（只做 @ 去重；巡更不读不写，已读看平台 `liked`） | `browse.py` | `cmd_seen:173` |
| **平台已赞查询**（`archive/has/like`，已赞跳过） | `browse.py` | `cmd_liked:111` |
| **@ 主号 / 楼中楼回复** | `comment.py` | `cmd_reply:40` |
| **发评论原语**（POST `/x/v2/reply/add`） | `comment.py` | `post_reply:21`（`draft.py:114` 复用） |
| **自发评论** | `comment.py` | `cmd_comment:250` |
| **评论区水军快筛** | `comment.py` | `fetch_hot_comments:186` `cmd_comment_check:200` |
| **匿名可见性自检**（阿瓦隆；当场只记未定，过宽限期后 `visibility-check` 复查） | `comment.py` | `anon_get:336` `visible_anon:351` `cmd_check_reply:378` `cmd_visibility_check:390` |
| **陌生人草稿状态机**（pending→approved/discarded/expired/failed） | `draft.py` | `cmd_draft:44` `load_drafts:23` `save_drafts:38` |
| **通知（@我 / 回复我）** | `notify.py` | `cmd_notify:135` `radar_unread:198` |
| **私信读 + 时间水位** | `notify.py` | `cmd_dm:73` |
| **私信发 + 白名单** | `notify.py` | `cmd_msg:18` |
| **动态发 / 删** | `dynamic.py` | `cmd_dynamic:15` `cmd_dynamic_del:59` |
| **反馈权重 / 证据** | `feedback.py` | `cmd_feedback:12` |
| **统计（兴趣线 + 权重 + 已看数）** | `feedback.py` | `cmd_stats:43` |
| **活跃度判读（活跃/沉默/故障）** | `feedback.py` | `cmd_engagement:65` |
| **抽帧九宫格 / 硬字幕长图** | `media/frames.py` | `pick_points:203` `build_grid:216` `main:259` |
| **稀疏下载**（moov 解析、GOP 区间、零填充） | `media/mp4_sparse.py` | `_SparsePlan:78` `sparse_plan:145` `build_sparse:184` |
| **调度模式（all/valley/每 N 分钟）** | `schedule.py` | `build_rrule()` `build_interval_rrule()` `plan()` `save_state()` |
| **下一次醒点（节奏）** | `plan.py` | `next_wake()` `rest_min()` `last_seen()` `wake_rrule()`（11-13 老板「你循完一次后自动设定下次唤醒时间不就行了？」+「节奏只有『看完一条歇 1–10 分钟』这一条」→ 醒点 = 上一条记录 + 1–10 分钟，写一次性闹钟）|
| **cookie 失效自救（扫码）** | `bili_qr_login.py` | 脚本体（`QR_PATH` 输出二维码 → 轮询 → 跟随 crossDomain → 覆写 cookie） |

---

## 5. 配置键 → 读取点 → 作用

⚠️ **运行态 config 在 `state_dir()/config.json`**（= `state/config.json`），
仓库里的 `templates/config.json` 只是模板；`.gitignore` 已忽略 `config.json`。改完**立即生效**（无缓存）。

| 配置段 | 键 | 读取点 | 作用 |
|---|---|---|---|
| `mention` | `enabled` `name` | `comment.py:47-48` | @ 主号的两道开关闸 |
| `mention` | `mid` | `notify.py:82` | `dm` 默认读谁的会话（主号 mid） |
| `mention` | `per_hour` `per_day` `per_round` `min_score` `template` `forbid` | `comment.py:46-85` `cmd_rate:140` | @ 频控 / 打分门槛 / 正文模板 / 敏感词 |
| `comment_check` | `num` `warn_ratio` `name_keywords` `ai_patterns` | `comment.py:190-194` | 水军快筛参数（`name_keywords` 也被 `draft.py:66` 用来拒水军昵称入稿） |
| `draft` | `enabled` `per_12h` `per_24h` `reply_interval_days` `forbid` | `draft.py:61-148` | 草稿开关 / 频控 / 同人 30 天 / 敏感词 |
| `write.<kind>` | `enabled` `per_hour` `per_day` `forbid` `allow_mid` `same_video_once` | `gates.py:79`；`comment.py:257-268`；`dynamic.py:27`；`notify.py:82` | 写操作闸（kind = `comment`/`dynamic`/`message`） |
| `write` | `cooldown_sec` `cooldown_jitter_sec` | `comment.py:105` `:310`、`draft.py:164`、`dynamic.py:41`、`notify.py:51`、`like.py:49`（都走 `gates.write_gap`） | 写冷却：下限 + 随机加时（`[cooldown_sec, cooldown_sec+jitter]` 里掷，固定节拍本身就是机器味）；`cooldown_jitter_sec=0` = 旧行为 |
| `budget` | `max_push_per_round` `min_total_score` | `comment.py`（`floor = 14 if raw is None else int(raw)`；`floor > 0` 才卡分） | `min_total_score` 2026-11-02 起是 `comment --score` 硬闸；**11-13 老板「不要设定阈值」→ 置 0 = 不卡分**（0 不再被旧写法的 `or 14` 吞回）。`max_push_per_round` 代码不读，只在 SKILL/charter 层遵守 |
| `schedule` | `mode` `rrule` | 由 `schedule.py` 写 | 记录，供报告引用；DSH 用 `schedule_create` 建任务 |

---

## 6. 状态文件（运行时，`state_dir()` = `state/`）

`state_dir()` 默认 `<仓库根>/state`（`core.py:36` 的 `REPO_ROOT` = `parents[2]`），可用 `INTERESTS_DIR` 覆盖；**不再向上找 `skills/` 标记**。

| 文件 | 写者 | 作用 |
|---|---|---|
| `profile.md` | 人（模型不许改） | 兴趣线 |
| `charter.md` | 人 | 判据/红线 |
| `config.json` | 人 / `rate` / 失败自动关闸 | 运行配置（见 §5） |
| `weights.json` | `feedback.cmd_feedback` | 主题权重 |
| `evidence.jsonl` | `feedback.cmd_feedback` | 反馈证据 |
| `seen.md` | `comment.cmd_reply` | @ 去重账本（`mentioned`/`replied`）；巡更不读不写，判断已读看 `browse.cmd_liked` |
| `out/<YYYY-MM-DD>.md` | 模型 | 每日报告 |
| `mention-log.jsonl` | `comment.cmd_reply` | @ 记录（频控/冷却靠它） |
| `mention-fails.json` | `gates.note_failure` | @ 失败计数（≥3 关闸） |
| `write-log.jsonl` | `gates._record_write` | 所有写操作账本（频控/冷却靠它） |
| `write-fails-<kind>.json` | `gates._write_fail` | 写失败计数（≥3 关闸） |
| `visibility-log.jsonl` | `gates.record_visibility` | 可见性复查账本（追加式：ts/bv/rpid/visible_anon）；软拦熔断靠它 |
| `ALERTS.md` | `gates._alert` | 告警落盘（stderr 没人看，下一巡必须能读到） |
| `drafts.jsonl` | `draft.load/save_drafts` | 草稿状态机 |
| `dm-state.json` | `notify.cmd_dm` | 私信时间水位 |
| `notify-state.json` | `notify.cmd_notify` | @/回复 时间水位 |
| `frames/frames_<BV>.png` `+.json` | `media/frames.main` | 抽帧产物 |

仓库外：
- cookie：`<工作区>/config/bilibili_cookies.txt`（也认历史名 `bilibili.txt`；路径可由 `BILI_COOKIE_FILE` 覆盖，`core.py:81`）
- 二维码：`state/tmp/qr-<ts>.png`（`bili_qr_login.py`）

---

## 7. 外部 API（B站）调用点

| 接口 | 调用点 |
|---|---|
| `/x/web-interface/nav`（wbi keys / 登录校验） | `client.py:93`、`browse.py:16`、`notify.py:56` `:97`、`media/frames.py:74` |
| `/x/web-interface/wbi/search/type`（搜索） | `browse.py:35` |
| `/x/web-interface/view`（视频元信息 aid/cid） | `browse.py:148`、`comment.py:91` `:211` `:297` `:352`、`draft.py:158`、`like.py:38`、`media/frames.py:90` |
| `/x/web-interface/archive/has/like`（平台已赞查询） | `browse.py:118` |
| `/x/player/wbi/v2`（字幕，**必须签名**） | `browse.py:131`、`media/frames.py:122` |
| `/x/player/wbi/playurl`（抽帧直链） | `media/frames.py:103` |
| `/x/v2/reply/add`（发评论/@/回复） | `comment.py:20`（`post_reply`）、`comment.py:309`（自发） |
| `/x/v2/reply?sort=2`（热评） | `comment.py:187` |
| `/x/v2/reply/wbi/main`（匿名读评论，验证可见性） | `comment.py:364` |
| `/x/msgfeed/at` `/x/msgfeed/reply` `/x/msgfeed/unread` | `notify.py:169-177` `:198` |
| `/x/dynamic/feed/create/dyn`（发动态，**只吃 JSON body**） | `dynamic.py:60` |
| `dynamic_svr/rm_dynamic`（删动态） | `dynamic.py:73` |
| `api.vc.bilibili.com/web_im/v1/web_im/send_msg`（发私信） | `notify.py:64` |
| `api.vc.bilibili.com/svr_sync/v1/svr_sync/fetch_session_msgs`（读私信） | `notify.py:88` |

---

## 8. 测试地图

零第三方依赖，纯 `unittest` + mock，**不碰真实账号/网络/凭据**：

```bash
cd <skill>/scripts && python -m unittest discover tests -v
```

| 文件 | 覆盖 | 用例 |
|---|---|---|
| `test_backoff.py` | 退避/熔断 | `test_retry_sleep_exponential` `..._cap_60` `test_fuse_dies_after_3` `test_note_ok_resets_streak` `test_fuse_not_triggered_below_3` `test_get_business_code_no_retry` |
| `test_cli.py` | CLI 参数表（闸门文案提到的开关必须真的存在） | 3 例 |
| `test_core.py` | `state_dir` / `cookie_path` 路径口径 | `TestStateDir` `TestCookiePath` `TestWorkspaceRoot` |
| `test_dm.py` | dm 水位（自己消息不推水位） | `TestDmWatermark` 下 5 例 |
| `test_draft.py` | 草稿状态机 | 入稿校验 / 同人 30 天 / 水军昵称拒 / 24h 过期 / 审批 / 失败计数 |
| `test_engagement.py` | 活跃度三分支 + 窗口 | 5 例 |
| `test_frames_plan.py` | `_SparsePlan` sample→offset 映射（stts/stsc 坑） | 5 例 |
| `test_jitter.py` | 抖动范围 / 干跑不睡 / 越界拒绝 / 记账 / 歇息下限与 kind / min>max 拒绝 / 收尾打卡不等待 / rest 与 close 互斥 / 看片计时落 dur_sec / watch 越界拒绝 / watch 与 rest・close 互斥 / 看片 600 秒封顶 / 短于 10 分钟不封顶 / 时长格式化 | 14 例 |
| `test_like.py` | 点赞闸（开关关 / 干跑不落账 / 赞过再赞 / `--cancel` 绕同一视频闸） | 4 例 |
| `test_liked.py` | 平台已赞查询（true / false / parser） | 3 例 |
| `test_plan.py` | 歇息区间 1–10 分钟 / 用 `randint` 掷 / `last_seen` 认 open・rest・close 三种记录 / `next_wake` = 上一条 + 1–10 / 不排过去的闹钟 / `wake_rrule` 一次性 / `gate` 只挡同一分钟 | 7 例 |
| `test_schedule.py` | rrule 生成（DAILY+BY 部件 / MINUTELY 间隔无 BY / 随机分钟范围 / 拨钟提前量） | 10 例 |
| `test_text_fold.py` | 字幕折行 `fold_text`（不丢字 / 每行不超宽 / 优先句末标点 / 无标点硬切 / `--wrap 0` 原样）+ 每个入口脚本都调 `enable_utf8_stdout` + `sub --wrap` 解析 | 13 例 |
| `test_write_cooldown.py` | 写冷却（两账本取最新） | 5 例 |
| `test_visibility.py` | 阿瓦隆软拦（复查队列宽限期/去重/排除楼中楼、24h 滚动窗口计数、阈值才熔断且不重复写配置、告警落盘、账本追加不覆盖） | 16 例 |
| `test_write_gap.py` | 写操作随机间隔（config 读取 / 缺省 / jitter=0 即固定 / 掷高了照样拦 / 掷低了放行 / 掷的区间就是 [下限, 下限+随机]） | 6 例 |

**规矩**：改核心闸逻辑（draft/engagement/冷却/退避）**必须跑一遍全绿**；新功能补测试。全量用例数只写在 `AGENTS.md`（`tests/test_docs_consistency.py` 会比），这里不重复。

---

## 9. 约定与坑（改代码前必读）

1. **零 `__init__.py`**：`bili_radar/` 是隐式命名空间包，**目录即领域**。新功能往对应域模块加，**禁止再长大文件**。
2. **域模块互不 import**（只依赖 `core`/`client`/`gates`）。唯一例外 `draft → comment.post_reply`。
3. **外部调用只走 CLI**：`python scripts/radar.py <cmd>`，**不要直接 `import bili_radar.*`** 当库用。
4. **写操作默认干跑**：所有写命令（reply/comment/dynamic/msg/draft approve）**默认 dry-run**，真发要 `--yes`；干跑不触发写冷却。
5. **闸写在代码里，不靠提示词**：新增写能力必须过 `_write_gate` + 敏感词 fail-closed + 频控 + `--yes`。
6. **删动态不冷却**（`_write_gate(..., rate=False)`，纠错优先）。
7. **字幕必须 wbi 签名**（`player/wbi/v2`）：旧接口 `x/player/v2` 会返回**别的视频的字幕**（2026-10-15 事故）。`cmd_sub` 另有语速合理性校验兜底输出里 `text` 是整行原文、`text_wrapped` 是按 `--wrap`（默认 80 字）折好的版本 —— **读字幕用 `text_wrapped`**，整行 5000 字会被 read 工具按单行 2000 字截断（2026-11-19 第 19 巡踩过）。
8. **`media/frames.py` 自带一份请求/wbi 代码**（`http_get_json`/`wbi_keys`/`wbi_sign`），**不从 `client.py` 走** —— 因为抽帧是独立入口。改请求层退避时**两处都要看**。
9. **抽帧在线拉流会崩**：沙箱 ffmpeg 拉 CDN 流段错误 → 自动降级**稀疏下载**（`mp4_sparse`），非 faststart 才回退整片下载。这是 `frames.py:314`（`sparse_plan`）→ `:318`（回退 `download_video`）的分支逻辑。
10. **`bili_qr_login.py` 不再用 requests**：全 urllib；`qrcode` 只在出图时 import（缺包 → 打印 `QR_URL` + `MISSING_DEP`，exit 4），是 cookie 失效时的免手动导出兜底。
11. **`state_dir()` 定位法**：`$INTERESTS_DIR` 或 `<仓库根>/state`，**别向上找标记目录**（OpenClaw 那套已废弃：包化后踩过一次坑）。
12. **判重/权重/阈值是算术（脚本做），打分是判断（模型做）** —— 别把判断塞进脚本。
13. 改完代码**顺手更新本文件行号**；提交带版本号（仓库有 bump 规矩的话）。
14. **Windows 控制台/管道默认 GBK，每个入口脚本都要调 `enable_utf8_stdout()`**（`core.py:52`）：`tests/test_text_fold.py` 会遍历 `scripts/*.py` 检查漏没漏。自己临时写的 `python -c 'print(中文)'` 不在保护范围，用 `python -X utf8 -c ...` 或先 `set PYTHONUTF8=1`（原样报错：`'gbk' codec can't encode character '\u2728'`）。

---

## 10. 常用改动 Playbook

| 任务 | 步骤 |
|---|---|
| **加一个子命令** | ① 对应域模块写 `cmd_xxx(a)` ② `cli.py:build_parser()` 里 `add_parser` + `set_defaults(fn=cmd_xxx)` ③ 若是一类新写操作 → 走 `_write_gate` ④ 补测试 ⑤ 更新本文件 §3/§4 |
| **调频控** | 改 `state/config.json` 对应段（`mention` / `write.<kind>` / `draft`），或 `radar.py rate --per-hour N`（仅 mention）；不用改代码、不用重启 |
| **加一个写操作类型** | 在 `config.json.write` 增 `<kind>` 段 + 代码里 `_write_gate("<kind>")` + `_write_fail(d,"<kind>")` |
| **改请求退避策略** | `client.py:_retry_sleep` / `_note_fail` / `get`；**同步检查 `media/frames.py:http_get_json`** |
| **改抽帧排版** | `media/frames.py:build_grid` `pick_points` |
| **新增兴趣来源渠道** | 目前只有 B站；`charter.md` 平台口径 + 新增域模块（建议独立域，别塞 browse） |
