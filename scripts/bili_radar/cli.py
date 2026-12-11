#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
radar.py —— 兴趣雷达入口：argparse 路由 + 全量 re-export（兼容测试与旧调用方）。

模块结构（scripts/）：
  core.py        基础设施：常量/路径/cookie/配置/die
  bili_client.py B站请求层：退避/熔断/wbi/csrf/GET+POST
  gates.py       写操作闸：冷却/频控/失败关闸/账本
  browse.py      浏览域：check/搜索/字幕/seen
  comment.py     评论域：@主号/自发评论/快筛/可见性
  draft.py       草稿审核状态机
  notify.py      通知与私信（dm 水位 / msg 白名单）
  dynamic.py     动态发/删
  feedback.py    反馈记账/统计/活跃度
  frames.py      抽帧看画面（含 mp4_sparse 稀疏下载）
  tests/         unittest（35 用例，零网络）
"""
import argparse

# ── 基础设施 & 请求层 ──────────────────────────────────────────
from bili_radar.client import (_BACKOFF, _note_fail, _note_ok, _retry_sleep, csrf_from_cookie,
                         get, post_form, post_json, wbi_keys, wbi_sign)
from bili_radar.core import API, UA, clean, cookie_path, die, load_cookie, read_config, state_dir

# ── 写操作闸 ───────────────────────────────────────────────────
from bili_radar.gates import (_ago_h, _record_write, _write_cooldown, _write_fail, _write_gate,
                   atomic_write_config, backup_config, mention_log, note_failure, write_log)

# ── 域模块 ─────────────────────────────────────────────────────
from bili_radar.browse import (cmd_check, cmd_desc, cmd_feed, cmd_liked, cmd_search, cmd_seen,
                       cmd_sub, fetch_subtitle_text, fold_text)
from bili_radar.cfg_tool import (cmd_cfg_approve, cmd_cfg_proposals, cmd_cfg_propose,
                   cmd_cfg_reject, cmd_cfg_restore, cmd_cfg_set, cmd_cfg_set_many)
from bili_radar.history import (append_change, append_observe, append_rollback,
                   cmd_cfg_log, cmd_cfg_observe, diff_params)
from bili_radar.comment import (anon_get, cmd_check_reply, cmd_comment, cmd_comment_check,
                     cmd_rate, cmd_reply, cmd_visibility_check, fetch_hot_comments, post_reply,
                     visible_anon)
from bili_radar.draft import cmd_draft, drafts_file, load_drafts, save_drafts
from bili_radar.dynamic import cmd_dynamic, cmd_dynamic_del
from bili_radar.feedback import cmd_engagement, cmd_feedback, cmd_stats
from bili_radar.jitter import cmd_jitter
from bili_radar.like import cmd_like
from bili_radar.notify import cmd_dm, cmd_msg, cmd_notify, radar_unread
from bili_radar.verify_params import cmd_verify_params


def build_parser():
    """搭参数表（独立出来供测试断言：错误提示里提到的开关必须真的存在）。"""
    ap = argparse.ArgumentParser(description="兴趣雷达 · 取数/判重/反馈")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check").set_defaults(fn=cmd_check)

    s = sub.add_parser("search")
    s.add_argument("--kw", required=True)
    s.add_argument("--num", type=int, default=20)
    s.add_argument("--pages", type=int, default=1)
    s.add_argument("--days", type=int, default=7)
    s.add_argument("--order", default="pubdate")
    s.set_defaults(fn=cmd_search)

    s = sub.add_parser("sub")
    s.add_argument("bv")
    s.add_argument("--max-chars", dest="max_chars", type=int, default=6000)
    s.add_argument("--wrap", type=int, default=80,
                   help="text_wrapped 的折行宽度（默认 80 字；0 = 不折，只要整行 text）")
    s.set_defaults(fn=cmd_sub)

    s = sub.add_parser("desc")
    s.add_argument("bv")
    s.add_argument("--max-chars", dest="max_chars", type=int, default=1200,
                   help="简介最多打多少字（默认 1200；desc_chars 给全文长度）")
    s.set_defaults(fn=cmd_desc)

    s = sub.add_parser("seen")
    s.add_argument("action", choices=["check", "add"])
    s.add_argument("rest", nargs="*")
    s.set_defaults(fn=cmd_seen)

    s = sub.add_parser("reply")
    s.add_argument("--bv", required=True)
    s.add_argument("--text", help="评论正文（必填：没有默认模板了，@ 必须写一句具体的话）")
    s.add_argument("--reply-to", dest="reply_to", help="楼中楼：回复某条评论的 rpid（带上 root/parent）")
    s.add_argument("--yes", action="store_true", help="真正发出（默认干跑，只打印会发什么）")
    s.set_defaults(fn=cmd_reply)

    s = sub.add_parser("feed")
    s.add_argument("--num", type=int, default=12, help="每次请求几条（默认 12）")
    s.add_argument("--rounds", type=int, default=1, help="翻几屏（默认 1，每屏间隔 1.2s）")
    s.set_defaults(fn=cmd_feed)

    s = sub.add_parser("liked")
    s.add_argument("--bv", required=True, help="查平台「赞过没有」（已赞 → 这一巡跳过）")
    s.set_defaults(fn=cmd_liked)

    s = sub.add_parser("like")
    s.add_argument("--bv", required=True)
    s.add_argument("--cancel", action="store_true", help="取消赞（不冷却、不计频控）")
    s.add_argument("--yes", action="store_true", help="真正发出（默认干跑）")
    s.set_defaults(fn=cmd_like)

    s = sub.add_parser("jitter")
    s.add_argument("--max-min", dest="max_min", type=int, default=3,
                   help="最多抖几分钟（默认 3；min-min=0 时三角分布、多数接近 0，否则均匀分布）")
    s.add_argument("--min-min", dest="min_min", type=int, default=0,
                   help="最少等几分钟（默认 0；串内歇息用 --min-min 1 --max-min 3 --rest）")
    s.add_argument("--rest", action="store_true",
                   help="标成串内歇息（jitter-log 的 kind=rest，不算巡更间隔）")
    s.add_argument("--close", action="store_true",
                   help="收尾打卡：只记一笔 kind=close（下一巡的间隔从这一刻算），不等待")
    s.add_argument("--watch", dest="watch", type=int, default=0, metavar="SEC",
                   help="看片计时：这条视频的秒数（6:54 → 414），记 kind=watch；配 --sleep 真花掉这段时间")
    s.add_argument("--sleep", action="store_true", help="真的睡这么久（不加只打印会等多久）")
    s.set_defaults(fn=cmd_jitter)

    s = sub.add_parser("check-reply")
    s.add_argument("--bv", required=True)
    s.add_argument("--rpid", required=True)
    s.set_defaults(fn=cmd_check_reply)

    s = sub.add_parser("visibility-check")
    s.add_argument("--yes", action="store_true",
                   help="真查（默认空跑，只列待复查的）")
    s.add_argument("--grace-min", dest="grace_min", type=int, default=30,
                   help="发出后至少过多少分钟才复查（默认 30，审核延迟期不判死）")
    s.add_argument("--limit", type=int, default=5,
                   help="一次最多复查几条（默认 5，0 = 不限）")
    s.set_defaults(fn=cmd_visibility_check)

    s = sub.add_parser("rate")
    s.add_argument("--per-round", dest="per_round", type=int)
    s.add_argument("--per-hour", dest="per_hour", type=int)
    s.add_argument("--per-day", dest="per_day", type=int)
    s.set_defaults(fn=cmd_rate)

    s = sub.add_parser("feedback")
    s.add_argument("--topic", required=True)
    s.add_argument("--signal", required=True, choices=["like", "skip", "note"],
                   help="like=有用 / skip=没用 / note=只留证据不动权重")
    s.add_argument("--bv")
    s.add_argument("--score", type=int)
    s.add_argument("--note")
    s.set_defaults(fn=cmd_feedback)

    s = sub.add_parser("draft")
    s.add_argument("action", choices=["new", "list", "approve", "discard", "stats"])
    s.add_argument("--bv")
    s.add_argument("--rpid", help="要回复的那条评论 id")
    s.add_argument("--from", dest="from_uname", help="对方昵称（记草稿用）")
    s.add_argument("--text")
    s.add_argument("--pending", action="store_true", help="list 只列待审")
    s.add_argument("--yes", action="store_true", help="approve 真发（默认干跑）")
    s.add_argument("id", nargs="?")
    s.set_defaults(fn=cmd_draft)

    s = sub.add_parser("comment-check")
    s.add_argument("--bv", required=True)
    s.add_argument("--num", type=int, default=0, help="拉多少条热评（默认 config.comment_check.num）")
    s.set_defaults(fn=cmd_comment_check)

    s = sub.add_parser("comment")
    s.add_argument("--bv", required=True)
    s.add_argument("--text", required=True, help="自发评论正文（≤200 字，无需 @ 主号）")
    s.add_argument("--score", type=int, help="B2：候选综合评分（低于 budget.min_total_score 会被拒发）")
    s.add_argument("--yes", action="store_true", help="真正发出（默认干跑）")
    s.set_defaults(fn=cmd_comment)

    s = sub.add_parser("dynamic")
    s.add_argument("--text", required=True, help="动态正文（≤200 字）")
    s.add_argument("--yes", action="store_true", help="真正发出（默认干跑）")
    s.set_defaults(fn=cmd_dynamic)

    s = sub.add_parser("dynamic-del")
    s.add_argument("--dyn-id", dest="dyn_id", required=True, help="要删的动态 id（dyn_id_str）")
    s.add_argument("--yes", action="store_true", help="真正删除（默认干跑）")
    s.set_defaults(fn=cmd_dynamic_del)

    s = sub.add_parser("msg")
    s.add_argument("--mid", required=True, help="收件人 uid（必须在 config.write.message.allow_mid 白名单里）")
    s.add_argument("--text", required=True, help="私信正文（≤200 字）")
    s.add_argument("--yes", action="store_true", help="真正发出（默认干跑）")
    s.set_defaults(fn=cmd_msg)

    s = sub.add_parser("dm")
    s.add_argument("--mid", help="对方 mid（默认 config.json 的 mention.mid = 主号）")
    s.add_argument("--size", type=int, default=20, help="拉多少条（默认 20）")
    s.add_argument("--new-only", dest="new_only", action="store_true",
                   help="只列时间水位之后的新消息")
    s.set_defaults(fn=cmd_dm)

    s = sub.add_parser("notify")
    s.add_argument("--new-only", dest="new_only", action="store_true",
                   help="只列比上次新的（用时间水位，不靠未读计数）")
    s.set_defaults(fn=cmd_notify)
    sub.add_parser("stats").set_defaults(fn=cmd_stats)

    s = sub.add_parser("verify-params")
    s.add_argument("--json", action="store_true", help="结构化输出（供 cron/脚本解析；conflict>0 → exit 3）")
    s.set_defaults(fn=cmd_verify_params)

    s = sub.add_parser("config")
    csub = s.add_subparsers(dest="cfg_action", required=True)
    p = csub.add_parser("set")
    p.add_argument("path", help="点分路径，如 mention.per_hour")
    p.add_argument("value", help="新值（先按 JSON 解析，失败按字符串）")
    p.add_argument("--yes", action="store_true", help="真正写入（默认干跑，只打印 before → after）")
    p.add_argument("--reason", help="变更理由（记入账本；只记人明说的，不编造）")
    p.add_argument("--actor", choices=["boss", "agent"], default="agent",
                   help="谁改的（默认 agent；老板亲自跑可写 boss）")
    p.add_argument("--approved-by", dest="approved_by",
                   help="敏感项（cfg_tool.SENSITIVE）的老板批准原话——留痕入账本，否则只能走 propose/approve")
    p.set_defaults(fn=cmd_cfg_set)
    p = csub.add_parser("set-many")
    p.add_argument("items", nargs="+", metavar="段.键=值",
                   help="一次改多项，如 mention.per_hour=0 write.comment.per_hour=1（只备份一次）")
    p.add_argument("--yes", action="store_true", help="真正写入（默认干跑，只打印 before → after）")
    p.add_argument("--reason", help="变更理由（逐项记入账本；只记人明说的，不编造）")
    p.add_argument("--actor", choices=["boss", "agent"], default="agent",
                   help="谁改的（默认 agent；老板亲自跑可写 boss）")
    p.add_argument("--approved-by", dest="approved_by",
                   help="含敏感项时必填的老板批准原话（留痕入账本）")
    p.set_defaults(fn=cmd_cfg_set_many)
    p = csub.add_parser("restore")
    p.add_argument("name", nargs="?", help="备份文件名（config.json.bak-<ts>）")
    p.add_argument("--list", action="store_true", help="列出所有备份")
    p.add_argument("--yes", action="store_true", help="真正恢复（默认干跑）")
    p.set_defaults(fn=cmd_cfg_restore)
    p = csub.add_parser("log")
    p.add_argument("--param", help="只看某参数（如 mention.per_hour）")
    p.add_argument("--json", action="store_true", help="结构化输出")
    p.set_defaults(fn=cmd_cfg_log)
    p = csub.add_parser("observe")
    p.add_argument("change_id", help="要补观察的那次变更 id（config log 里看）")
    p.add_argument("--note", required=True, help="观察内容（后来效果如何）")
    p.set_defaults(fn=cmd_cfg_observe)
    p = csub.add_parser("propose")
    p.add_argument("path", help="点分路径，如 mention.per_hour")
    p.add_argument("value", help="想改成的值（先按 JSON 解析，失败按字符串）")
    p.add_argument("--reason", help="申请理由（记入申请与账本）")
    p.set_defaults(fn=cmd_cfg_propose)
    p = csub.add_parser("approve")
    p.add_argument("id", help="申请 id（config proposals 看）")
    p.set_defaults(fn=cmd_cfg_approve)
    p = csub.add_parser("reject")
    p.add_argument("id", help="申请 id（config proposals 看）")
    p.add_argument("--reason", help="驳回理由")
    p.set_defaults(fn=cmd_cfg_reject)
    p = csub.add_parser("proposals")
    p.add_argument("--all", action="store_true", help="含已批/已驳的历史")
    p.add_argument("--json", action="store_true", help="结构化输出")
    p.set_defaults(fn=cmd_cfg_proposals)

    s = sub.add_parser("engagement")
    s.add_argument("--days", type=int, default=14, help="统计窗口（默认 14 天）")
    s.set_defaults(fn=cmd_engagement)

    return ap


def main():
    a = build_parser().parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()

# 兼容：旧脚本/测试直接 import radar 时拿到的符号集合 = 上面全部 re-export。
# 需要更多符号（如 datetime）时请在对应域模块里 import，不要往这里塞。