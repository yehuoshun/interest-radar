#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""comment.py —— 评论域：@ 主号 / 自发评论 / 楼中楼回复 / 评论快筛 / 可见性自检。"""
import hashlib as _h
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime

from bili_radar.client import csrf_from_cookie, get, wbi_keys, wbi_sign
from bili_radar.core import API, UA, cookie_path, die, load_cookie, read_config, state_dir
from bili_radar.gates import (_ago_h, _record_write, _write_cooldown, _write_fail,
                   _write_gate, atomic_write_config, backup_config, fuse_if_soft_blocked,
                   mention_log, note_failure, pending_visibility, record_visibility,
                   soft_block_count, visibility_log, write_log, write_gap)


def post_reply(bv: str, aid: int, text: str, reply_to, cookie: str, jct: str):
    """POST /x/v2/reply/add，返回 res json。网络异常 die。reply_to 非空 = 楼中楼回复。"""
    fields = {"type": 1, "oid": aid, "message": text, "csrf": jct,
              "plat": 1, "ordering": "heat"}
    if reply_to:
        fields["root"] = str(reply_to)
        fields["parent"] = str(reply_to)
    body = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(f"{API}/x/v2/reply/add", data=body, headers={
        "User-Agent": UA, "Referer": f"https://www.bilibili.com/video/{bv}",
        "Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded",
    })
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except Exception as e:  # noqa: BLE001
        die(f"发评论请求失败：{type(e).__name__}: {e}", 8)


def cmd_reply(a):
    """在视频评论区 @ 某人（默认干跑；真正发要 --yes + config 开关 + 昵称）。

    闸（四道，全在代码里，不靠提示词）：
      ① config.json 的 mention.enabled 必须为 true，且 mention.name 非空
      ② 必须显式 --yes（默认干跑）
      ③ 同一 BV 只发一次（查 seen.md 里的 mentioned 记录）
      ④ 正文 ≤ 150 字，且必须含 @nickname
    """
    cfg = read_config().get("mention") or {}
    name = (cfg.get("name") or "").strip()
    if not cfg.get("enabled"):
        die("闸①：config.json 里 mention.enabled 不是 true —— 拒绝发评论", 4)
    if not name:
        die("闸①：config.json 里 mention.name 为空（@ 谁？）—— 拒绝发评论", 4)

    d = state_dir()
    f = d / "seen.md"
    # 闸③：同一视频只发一条「主动 @ 推荐」；楼中楼回复（--reply-to）不受此限
    if (not getattr(a, "reply_to", None)) and f.exists() and any(
            a.bv in l and "mentioned" in l for l in f.read_text(encoding="utf-8").splitlines()):
        die(f"闸③：{a.bv} 已经 @ 过了 —— 同一视频只发一次", 5)

    # 闸⑥：滚动窗口频控（都在 config.json 的 mention 里，0 = 不限）—— 新号防高强度
    log = mention_log(d)
    per_hour = int(cfg.get("per_hour") if cfg.get("per_hour") is not None else 1)
    per_day = int(cfg.get("per_day") or 0)
    if per_hour > 0:
        n = sum(1 for r in log if _ago_h(r) < 1)
        if n >= per_hour:
            die(f"闸⑥：最近 1 小时已 @ 过 {n} 条（上限 {per_hour}/小时）—— 稍后再来", 11)
    if per_day > 0:
        n = sum(1 for r in log if _ago_h(r) < 24)
        if n >= per_day:
            die(f"闸⑥：最近 24 小时已 @ 过 {n} 条（上限 {per_day}/天）—— 不再发", 11)

    cookie = load_cookie()
    raw = cookie_path().read_text(encoding="utf-8")
    jct = csrf_from_cookie(raw)
    if not jct:
        die("cookie 里没有 bili_jct（csrf）—— 没法发评论", 6)

    # 2026-12-12：不再有默认文案。兜底句「@某人 这个值得看一眼」人人一个样，正是 AI 味的来源；
    # 没话说就别 @（@ 是最贵的动作：通知 + 两号关联）。楼中楼回复必须有正文才礼貌。
    text = (a.text or "").strip()
    if not text:
        die("闸④：正文为空 —— @ 必须自己写一句具体的话（没有默认模板了），实在没话说就别 @", 7)
    if name not in text:
        text = f"@{name} {text}"
    if len(text) > 150:
        die(f"闸④：正文 {len(text)} 字 > 150 字上限", 7)
    # 闸⑤：敏感词表（config.json 的 mention.forbid）—— 档案/项目名/路径一旦漏进来就拒发
    forbid = [w for w in (cfg.get("forbid") or []) if w and w in text]
    if forbid:
        die(f"闸⑤：正文命中敏感词 {forbid} —— 拒绝发（公开评论里不许出现这些）", 10)

    v = get(f"{API}/x/web-interface/view?bvid={a.bv}", cookie)["data"]
    aid, title = v["aid"], v.get("title")
    out = {"bvid": a.bv, "aid": aid, "title": title, "text": text,
           "url": f"https://www.bilibili.com/video/{a.bv}", "dry_run": not a.yes}
    if not a.yes:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        print("（干跑：要真发请加 --yes）", file=sys.stderr)
        return

    _write_cooldown(d, *write_gap(d))
    res = post_reply(a.bv, aid, text, getattr(a, "reply_to", None), cookie, jct)
    if res.get("code") != 0:
        # 风控类错误计数：连续失败就把开关关了（防账号被爆），等人来看
        hits = note_failure(d)
        if hits >= 3:
            cf = d / "config.json"
            try:
                cfgall = json.loads(cf.read_text(encoding="utf-8"))
                cfgall.setdefault("mention", {})["enabled"] = False
                cf.write_text(json.dumps(cfgall, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                print("⚠️ 连续 3 次发评论失败 → 已自动关掉 mention.enabled（防账号被爆），等本人来看", file=sys.stderr)
            except Exception:  # noqa: BLE001
                pass
        die(f"发评论被拒：code={res.get('code')} msg={res.get('message')}（累计失败 {hits} 次）", 9)
    rpid = ((res.get("data") or {}).get("rpid_str") or (res.get("data") or {}).get("rpid"))
    # 发完不再当场 3 秒查可见性（2026-12-12）：审核延迟会假阴，且顶层列表查不准。
    # 当场只记「未定」，交给 `radar.py visibility-check` 过宽限期后复查并回写。
    vis = None
    note = "未验证（待复查：radar.py visibility-check）"
    # 楼中楼回复记 `replied`（不含 mentioned），不触发阰③「同一视频只发一条」——
    # 那道闸只管「主动 @ 推荐」，而回复主号 @ 我的指令是另一类行为。
    kind = "replied" if getattr(a, "reply_to", None) else "mentioned"
    with f.open("a", encoding="utf-8") as fh:
        extra = f" | reply_to={a.reply_to}" if getattr(a, "reply_to", None) else ""
        fh.write(f"{time.strftime('%Y-%m-%d')} | bilibili | {a.bv} | {kind} | {title} | rpid={rpid}{extra} | {note}\n")
    with (d / "mention-log.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"),
                             "bv": a.bv, "rpid": rpid, "visible_anon": vis,
                             "kind": kind,
                             **({"reply_to": str(a.reply_to)} if getattr(a, "reply_to", None) else {})},
                            ensure_ascii=False) + "\n")
    out.update({"posted": True, "rpid": rpid, "visible_anon": vis, "verdict": note})
    # 硬失败之外的软拦（code=0 但匿名不可见）只有在复查之后才算数；
    # 但历史上攒的软拦已经够多时，这一次发出就顺手熔断（不必等复查）。
    try:
        fuse_if_soft_blocked(d, "mention")
    except BaseException:  # noqa: BLE001 —— 熔断是降级路径，绝不能炸主流程
        pass
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_rate(a):
    """看 / 改频控参数（都在 config.json 的 mention 里，改完立即生效）。"""
    d = state_dir()
    cfg = read_config().get("mention") or {}
    if a.per_round is None and a.per_hour is None and a.per_day is None:
        log = mention_log(d)
        now = datetime.now()
        h1 = sum(1 for r in log if _ago_h(r) < 1)
        h24 = sum(1 for r in log if _ago_h(r) < 24)
        print(json.dumps({
            "per_round": cfg.get("per_round", 1),
            "per_hour": cfg.get("per_hour", 1),
            "per_day": cfg.get("per_day", 0),
            "实际用量": {"最近 1 小时": h1, "最近 24 小时": h24, "历史合计": len(log)},
            "说明": "0 = 不限；per_round = 每轮上限，per_hour/per_day = 滚动窗口上限",
        }, ensure_ascii=False, indent=2))
        return
    # A3（2026-11-02）：人工改配置必须带备份（备份失败拒写），事后可 config restore
    if not backup_config(d):
        die("备份 config.json 失败 —— 拒绝写入（备份失败不提交）", 8)
    # B3（2026-11-02）：原子写 + 乐观锁（并发被改则重读重试，绝不覆盖别人的修改）
    old: dict = {}

    def mutate(cfg):
        ment = cfg.setdefault("mention", {})
        for k, v in (("per_round", a.per_round), ("per_hour", a.per_hour), ("per_day", a.per_day)):
            if v is not None:
                old[k] = ment.get(k)
                ment[k] = int(v)
        return cfg

    atomic_write_config(d, mutate)
    # A4（2026-11-02）：逐键入变更账本（rate 是我/老板代跑，actor 记 agent）
    from bili_radar.history import append_change
    for k, v in (("per_round", a.per_round), ("per_hour", a.per_hour), ("per_day", a.per_day)):
        if v is not None:
            append_change(d, actor="agent", param=f"mention.{k}",
                          before=old.get(k), after=int(v))
    new = read_config().get("mention") or {}
    print(f"✅ 频控已更新：per_round={new.get('per_round')} / per_hour={new.get('per_hour')} / "
          f"per_day={new.get('per_day')}（已自动备份+记账）")


def fetch_hot_comments(aid: int, cookie: str, ps: int = 10):
    """拉热门评论（sort=2 按热度），返回 [{user, like, content}]。接口验证于 bili_subtitle.py。"""
    url = f"{API}/x/v2/reply?type=1&oid={aid}&sort=2&ps={int(ps)}&nested=0"
    d = get(url, cookie)
    if d.get("code") != 0:
        return []
    out = []
    for r in (d.get("data") or {}).get("replies") or []:
        out.append({"user": ((r.get("member") or {}).get("uname") or ""),
                    "like": r.get("like", 0),
                    "content": ((r.get("content") or {}).get("message") or "")})
    return out


def cmd_comment_check(a):
    """轻量版评论区快筛（2026-10-27 老板拍板）：@ 分享前拉热评，规则统计疑似 AI 水军。

    只提示不拦截：命中警示阈值只影响推送文案（附一行提示），由本人定夺。
    规则全是确定性硬特征：数字昵称 / 昵称关键词（大肥鱼等）/ AI 句式 / 同质文案。
    """
    cfg = read_config().get("comment_check") or {}
    num = int(a.num or cfg.get("num", 10))
    warn_ratio = float(cfg.get("warn_ratio", 0.3))
    name_kw = [w for w in (cfg.get("name_keywords") or []) if w]
    ai_pats = [p for p in (cfg.get("ai_patterns") or []) if p]
    cookie = load_cookie()
    v = get(f"{API}/x/web-interface/view?bvid={a.bv}", cookie)["data"]
    cmts = fetch_hot_comments(v["aid"], cookie, num)
    if not cmts:
        print(json.dumps({"bv": a.bv, "total": 0, "verdict": "无评论可读"},
                         ensure_ascii=False, indent=2))
        return
    num_name = re.compile(r"^\d+$|^[\d\W]{6,}$")
    flags = {"数字昵称": 0, "昵称关键词": 0, "AI句式": 0, "同质文案": 0}
    hits = []
    contents = [c["content"] for c in cmts]
    dup = len(contents) - len(set(contents))
    if dup > 0:
        flags["同质文案"] = dup
    for c in cmts:
        why = []
        u = c["user"]
        if num_name.match(u) or (len(u) >= 8 and sum(ch.isdigit() for ch in u) / len(u) > 0.6):
            why.append("数字昵称")
            flags["数字昵称"] += 1
        if name_kw and any(k in u for k in name_kw):
            why.append("昵称关键词")
            flags["昵称关键词"] += 1
        if ai_pats and any(re.search(p, c["content"]) for p in ai_pats):
            why.append("AI句式")
            flags["AI句式"] += 1
        if why:
            hits.append({"user": u, "like": c["like"],
                         "content": c["content"][:60], "why": why})
    ratio = len(hits) / len(cmts)
    warn = ratio >= warn_ratio
    verdict = (f"⚠️ 评论区疑水军（{ratio:.0%} ≥ {warn_ratio:.0%}）——建议暂缓 @ 或推送时注明"
               if warn else f"正常（疑似 {ratio:.0%} < {warn_ratio:.0%}）")
    print(json.dumps({"bv": a.bv, "total": len(cmts), "suspicious": len(hits),
                      "ratio": round(ratio, 2), "warn_ratio": warn_ratio,
                      "flags": flags, "verdict": verdict, "hits": hits[:8]},
                     ensure_ascii=False, indent=2))


def cmd_comment(a):
    """自发评论（2026-10-27 老板放权：看到感兴趣的视频可以发，不强制 @ 主号、不属于雷达流程）。

    闸：① write.comment.enabled ② 显式 --yes ③ 非空且 ≤ 200 字
        ④ 敏感词（write.comment.forbid）fail-closed ⑤ 频控 ⑥ 同一视频只发一条
        ⑦ 连续失败 3 次自动关 write.comment.enabled
    """
    seg = _write_gate("comment")
    # B2（2026-11-02）：可选分数硬闸 —— 模型每轮评分后发 comment 时带 --score，
    # 低于 budget.min_total_score 代码直接拒发（分数只在模型推理里，不带就不拦、只提醒）
    if getattr(a, "score", None) is not None:
        # 2026-11-13：min_total_score 允许为 0（= 不卡分）。旧写法 `... or 14` 会把 0 吞回 14，
        # 老板说「不要设定阈值」后闸实际没关掉 —— 这里只把 None 当「没配」。
        raw = (read_config().get("budget") or {}).get("min_total_score", 14)
        floor = 14 if raw is None else int(raw)
        if floor > 0 and a.score < floor:
            die(f"闸⑧（B2）：分数 {a.score} < 下限 {floor}（budget.min_total_score）"
                f"—— 拒绝发，不达标的视频别硬推", 14)
    else:
        print("ℹ️ 没带 --score：本次不做分数闸校验（模型评分后建议带上，代码会硬校验）",
              file=sys.stderr)
    text = (a.text or "").strip()
    # 2026-11-13 实证踩坑：@ 主号走错了子命令（用 comment 代替 reply）不会报错，
    # 但这条评论只记 write-log，不进 mention-log、不查「同一视频只发一次」，
    # 于是 mention 频控形同不存在 —— 干跑时把人往正确命令上引一句。
    _nick = str((read_config().get("mention") or {}).get("name") or "").strip()
    if _nick and f"@{_nick}" in text and not getattr(a, "reply_to", None):
        print(f"⚠️ 正文里有 @{_nick}：这条走的是「自发评论」（只记 write-log）。"
              f"要 @ 主号请改用 `radar.py reply --bv {a.bv} --text \"@{_nick} …\"`"
              f"——那条才查 mention 频控和「同一视频只发一次」。",
              file=sys.stderr)
    if not text:
        die("闸③：正文为空 —— 拒绝发", 7)
    if len(text) > 200:
        die(f"闸③：正文 {len(text)} 字 > 200 字上限", 7)
    forbid = [w for w in (seg.get("forbid") or []) if w and w in text]
    if forbid:
        die(f"闸④：正文命中敏感词 {forbid} —— 拒绝发（公开评论里不许出现这些）", 10)
    d = state_dir()
    if seg.get("same_video_once", True):
        prev = [r for r in write_log(d) if r.get("kind") == "comment" and r.get("bv") == a.bv]
        if prev:
            die(f"闸⑥：{a.bv} 已发过自发评论 —— 同一视频只发一条", 13)

    cookie = load_cookie()
    jct = csrf_from_cookie(cookie_path().read_text(encoding="utf-8"))
    if not jct:
        die("cookie 里没有 bili_jct（csrf）—— 没法发评论", 6)
    v = get(f"{API}/x/web-interface/view?bvid={a.bv}", cookie)["data"]
    aid, title = v["aid"], v.get("title")
    out = {"kind": "comment", "bv": a.bv, "aid": aid, "title": title, "text": text,
           "url": f"https://www.bilibili.com/video/{a.bv}", "dry_run": not a.yes}
    if not a.yes:
        print(json.dumps(out, ensure_ascii=False, indent=2))
        print("（干跑：要真发请加 --yes）", file=sys.stderr)
        return
    _write_cooldown(d, *write_gap(d))
    fields = {"type": 1, "oid": aid, "message": text, "csrf": jct,
              "plat": 1, "ordering": "heat"}
    body = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(f"{API}/x/v2/reply/add", data=body, headers={
        "User-Agent": UA, "Referer": f"https://www.bilibili.com/video/{a.bv}",
        "Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            res = json.load(r)
    except Exception as e:  # noqa: BLE001
        die(f"发评论请求失败：{type(e).__name__}: {e}", 8)
    if res.get("code") != 0:
        n = _write_fail(d, "comment")
        die(f"发评论被拒：code={res.get('code')} msg={res.get('message')}（累计失败 {n} 次）", 9)
    rpid = ((res.get("data") or {}).get("rpid_str") or (res.get("data") or {}).get("rpid"))
    # 同上：当场不判可见性（审核延迟会假阴），只记未定，交给 visibility-check 复查。
    vis = None
    note = "未验证（待复查：radar.py visibility-check）"
    _record_write(d, {"ts": datetime.now().isoformat(timespec="seconds"),
                      "kind": "comment", "bv": a.bv, "rpid": str(rpid), "chars": len(text),
                      "visible_anon": vis})
    out.update({"posted": True, "rpid": str(rpid), "visible_anon": vis, "verdict": note})
    try:
        fuse_if_soft_blocked(d, "comment")
    except BaseException:  # noqa: BLE001
        pass
    print(json.dumps(out, ensure_ascii=False, indent=2))


def anon_get(url: str):
    """匿名 GET（不带 cookie）—— 用来验证"别人能不能看到"。"""
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Referer": "https://www.bilibili.com/",
        "Accept": "application/json, text/plain, */*",
    })
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def visible_anon(bv: str, rpid: str, pages: int = 3):
    """别人（未登录）能不能看到这条评论。返回 True/False/None(=查不准)。

    ⚠️ 楼中楼不算 —— 只查顶层（阿瓦隆拦楼中楼时接口对所有人都返回 0，查不出真假）。
    """
    _, mix = wbi_keys(load_cookie())
    aid = get(f"{API}/x/web-interface/view?bvid={bv}", load_cookie())["data"]["aid"]
    found = False
    for mode in (2, 3):
        nxt = 0
        for _ in range(pages):
            q = wbi_sign({"type": 1, "oid": aid, "mode": mode, "next": nxt, "ps": 20}, mix)
            try:
                d = anon_get(f"{API}/x/v2/reply/wbi/main?{q}").get("data") or {}
            except Exception:  # noqa: BLE001
                return None
            for x in (d.get("replies") or []):
                if str(x.get("rpid")) == str(rpid):
                    found = True
            nxt = (d.get("cursor") or {}).get("next") or 0
            if not nxt:
                break
        if found:
            return True
    return False


def cmd_check_reply(a):
    v = visible_anon(a.bv, a.rpid)
    verdict = {True: "公开可见 ✅", False: "匿名看不到 ⚠️（可能被阿瓦隆拦/审核中，主号自己能看到不代表公开）",
               None: "查询失败（网络/风控）"}[v]
    try:
        record_visibility(state_dir(), a.bv, a.rpid, v)
    except Exception:  # noqa: BLE001
        pass
    print(json.dumps({"bvid": a.bv, "rpid": a.rpid, "visible_anon": v, "verdict": verdict},
                     ensure_ascii=False, indent=2))


def cmd_visibility_check(a):
    """批量复查待验证的写操作（默认空跑，--yes 才真查并落账）。

    来历（2026-12-12）：发完 3 秒当场查太早（审核延迟会假阴），而阿瓦隆软拦是
    code=0 的「成功」，不进失败计数。这里过宽限期（默认 30 分钟）后复查，
    结果写 visibility-log.jsonl；24 小时内累计 3 次「匿名不可见」→ 自动关写开关 + ALERTS.md。
    """
    d = state_dir()
    todo = pending_visibility(d, grace_sec=a.grace_min * 60)
    if a.limit > 0:
        todo = todo[:a.limit]
    res = []
    if a.yes:
        for t in todo:
            try:
                v = visible_anon(t["bv"], t["rpid"], pages=2)
            except Exception:  # noqa: BLE001
                v = None
            record_visibility(d, t["bv"], t["rpid"], v)
            res.append({**t, "visible_anon": v})
    n = soft_block_count(d)
    out = {"dry_run": not a.yes, "pending": len(todo), "results": res,
           "soft_blocks_24h": n, "threshold": 3}
    if a.yes and n >= 3:
        try:
            fuse_if_soft_blocked(d, "mention")
            fuse_if_soft_blocked(d, "comment")
        except BaseException:  # noqa: BLE001
            pass
        out["fused"] = True
    print(json.dumps(out, ensure_ascii=False, indent=2))