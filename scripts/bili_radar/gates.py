#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""gates.py —— 写操作闸：写冷却 / 频控 / 失败自动关闸 / 账本。

依赖 core（state_dir/read_config/die）。comment/draft/notify/dynamic 的真发路径
必须过这里的闸（干跑不触发；删除类操作不冷却）。
"""
import json
import os
import random
import re
import shutil
import time
import uuid
from datetime import datetime

from bili_radar.core import die, read_config, state_dir


def atomic_write_config(d, mutate_fn, max_retries=3):
    """原子写 config.json：tmp 文件 + os.replace + 乐观锁（B3 · 2026-11-02）。

    mutate_fn(cfg) -> cfg（返回 None 表示无变化，不写）。
    提交前重读字节比对（内容 CAS）：期间被并发改过 → 重读重试最多 max_retries 次，
    仍冲突则 die（提示重跑，绝不覆盖别人的并发修改）。
    不用 mtime 做指纹（沙箱粗粒度时钟下同毫秒写会逃逸）。
    成功返回新配置 dict。对齐 SurfCore-Life 的 transactional CAS 原子性。
    """
    cf = d / "config.json"
    for attempt in range(max_retries + 1):
        try:
            blob = cf.read_bytes()
        except Exception as e:  # noqa: BLE001
            die(f"config.json 读取失败：{e}")
        try:
            cfg = json.loads(blob)
        except Exception as e:  # noqa: BLE001
            die(f"config.json 解析失败：{e}")
        new_cfg = mutate_fn(cfg)
        if new_cfg is None:
            return cfg
        tmp = d / f"config.json.tmp-{uuid.uuid4().hex[:8]}"
        tmp.write_text(json.dumps(new_cfg, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        # 提交前重读字节比对：期间被别人改过 → 重读重试（字节级，不吃粗粒度时钟的亏）
        if cf.read_bytes() != blob:
            tmp.unlink(missing_ok=True)
            continue
        os.replace(tmp, cf)
        return new_cfg
    die(f"config.json 在 {max_retries} 次重试期间仍被并发修改 —— 拒绝覆盖，请重跑", 9)


_BAK_TS_RE = re.compile(r"(\d{8})-(\d{6})")


def _bak_sort_key(p):
    """备份轮转排序键：按**文件名里的时间戳**，不是 mtime。

    坑：backup_config 用 shutil.copy2，会把被备份文件的 mtime 一起带过来，
    所以 bak 的 st_mtime 是「里面那份配置被写入的时间」，不是「备份的时间」。
    按 mtime 排会排错顺序（2026-11-18 查 11-14 那批 8 份 bak 时踩到）。
    名字里没有时间戳的异常文件排最前 → 最先被轮转掉。
    """
    m = _BAK_TS_RE.search(p.name)
    if m:
        return (1, m.group(1), m.group(2), p.name)
    return (0, "", "", p.name)


def backup_config(d):
    """写 config.json 前调用：复制现有文件为 config.json.bak-<ts>，保留最近 10 份。

    返回备份路径；备份失败返回 None —— **调用方必须拒绝继续写**（对齐
    SurfCore-Life 的「备份失败拒提交」）。轮转：超出 10 份删最旧。
    """
    f = d / "config.json"
    if not f.exists():
        return None
    bak = d / f"config.json.bak-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    try:
        shutil.copy2(f, bak)
    except Exception:  # noqa: BLE001
        return None
    baks = sorted(d.glob("config.json.bak-*"), key=_bak_sort_key)
    for old in baks[:-10]:
        try:
            old.unlink()
        except Exception:  # noqa: BLE001
            pass
    return bak


def note_failure(d) -> int:
    """记一次发评论失败，返回今天的累计失败次数（≥3 → 调用方关闸）。"""
    f = d / "mention-fails.json"
    today = time.strftime("%Y-%m-%d")
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        data = {}
    if data.get("date") != today:
        data = {"date": today, "count": 0}
    data["count"] = int(data.get("count", 0)) + 1
    try:
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return data["count"]


def write_log(d):
    """读写操作日志（write-log.jsonl，带 kind/时间戳），频控靠它。"""
    out = []
    f = d / "write-log.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    return out


def _write_cooldown(d, min_gap: float = 120.0, max_gap: float = 0.0):
    """写冷却：距上一次写操作（评论/动态/私信/@）不足 min_gap 秒 → die。

    只查真发（账本里记的 ts 都是发出去的）；干跑不算。删除类（dynamic-del）不冷却（纠错优先）。

    max_gap（2026-12-12）：给「不像定时器」用的随机间隔上界。min_gap 是硬下限，
    实际要求的间隔在 [min_gap, max_gap] 里随机掷一次再比；<= min_gap 时就是固定间隔。
    掷的是「这一次要等多久」，掷完不比当前 gap 小就放行。
    """
    last = None
    for f in (d / "write-log.jsonl", d / "mention-log.jsonl"):
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
                ts = r.get("ts")
                if ts:
                    t = datetime.fromisoformat(str(ts))
                    last = t if last is None or t > last else last
            except Exception:  # noqa: BLE001
                pass
    if last is not None:
        need = min_gap
        if max_gap and max_gap > min_gap:
            need = random.uniform(min_gap, max_gap)
        gap = (datetime.now() - last).total_seconds()
        if gap < need:
            die(f"写冷却：距上一次写仅 {gap:.0f}s（本次要求 ≥ {need:.0f}s）—— 防连击，稍后再发", 12)


def write_gap(d) -> tuple:
    """按 config 算出这次写要等的最小/最大间隔（秒）。

    write.cooldown_sec 是下限；write.cooldown_jitter_sec > 0 时在
    [cooldown_sec, cooldown_sec + jitter] 里随机等，避免固定节拍。
    """
    w = read_config().get("write") or {}
    lo = float(w.get("cooldown_sec", 120) or 120)
    extra = float(w.get("cooldown_jitter_sec") or 0)
    return lo, lo + extra


def _write_gate(kind: str, rate: bool = True) -> dict:
    """通用写闸：① 该 kind 的 enabled 必须 true；② 频控（per_hour/per_day，按 kind 各算）。

    返回 config.write[kind] 那一段（调用方还要做正文/白名单/敏感词校验）。
    rate=False 用于「删除类」操作（删不该被发帖频控拦住）。
    """
    seg = ((read_config().get("write") or {}).get(kind) or {})
    if not seg.get("enabled"):
        die(f"闸①：config.json 的 write.{kind}.enabled 不是 true —— 拒绝发送", 4)
    if not rate:
        return seg
    d = state_dir()
    log = [r for r in write_log(d) if r.get("kind") == kind]
    per_hour = int(seg.get("per_hour") or 0)
    per_day = int(seg.get("per_day") or 0)
    if per_hour > 0 and sum(1 for r in log if _ago_h(r) < 1) >= per_hour:
        die(f"闸⑤：{kind} 最近 1 小时已发够（上限 {per_hour}/小时）—— 稍后再来", 11)
    if per_day > 0 and sum(1 for r in log if _ago_h(r) < 24) >= per_day:
        die(f"闸⑤：{kind} 最近 24 小时已发够（上限 {per_day}/天）—— 不再发", 11)
    return seg


def _write_fail(d, kind: str) -> int:
    """记一次写失败，返回今日累计；连续 3 次 → 自动关掉该 kind 的开关（防账号被爆）。"""
    f = d / f"write-fails-{kind}.json"
    today = time.strftime("%Y-%m-%d")
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        data = {}
    if data.get("date") != today:
        data = {"date": today, "count": 0}
    data["count"] = int(data.get("count", 0)) + 1
    try:
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    if data["count"] >= 3:
        # B3（2026-11-02）：走原子写 + 乐观锁（熔断关闸也不准覆盖并发修改）
        try:
            def _m(c2):
                c2.setdefault("write", {}).setdefault(kind, {})["enabled"] = False
                return c2

            atomic_write_config(d, _m)
            print(f"⚠️ {kind} 连续 3 次失败 → 已自动关掉 write.{kind}.enabled（防账号被爆），等本人来看",
                  file=sys.stderr)
        except BaseException:  # noqa: BLE001 —— 熔断自关是降级路径：关不上也绝不能炸主流程
            pass
    return data["count"]


def _record_write(d, rec: dict):
    with (d / "write-log.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ── 阿瓦隆软拦（code=0 但匿名不可见）也要进熔断 ─────────────────────────────
# 来由（2026-12-12）：硬失败计数只认 API 的非 0 code，而阿瓦隆拦人是 code=0、
# 评论「发成功」但别人看不到。旧账本里 20 条 @ 全部 visible_anon=false，
# 「连续 3 次失败自动关闸」一次都没触发过。

VIS_RECHECK_SEC = 1800      # 发出后多久复查可见性（当场查太早，审核延迟会假阴）
SOFT_BLOCK_THRESHOLD = 3    # 24 小时内几次「匿名不可见」就熔断
SOFT_BLOCK_WINDOW_H = 24


def _read_jsonl(f):
    """读 jsonl 账本；文件不存在 / 坏行都跳过（账本只追加，坏行不该炸主流程）。"""
    out = []
    if not f.exists():
        return out
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:  # noqa: BLE001
            continue
    return out


def visibility_log(d):
    """可见性复查结果（visibility-log.jsonl）：每行 {ts,bv,rpid,visible_anon}。"""
    return _read_jsonl(d / "visibility-log.jsonl")


def record_visibility(d, bv, rpid, vis):
    """记一条复查结果（True/False/None），返回记录。追加写，不改原账本。"""
    rec = {"ts": datetime.now().isoformat(timespec="seconds"), "bv": bv,
           "rpid": str(rpid), "visible_anon": vis}
    with (d / "visibility-log.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def pending_visibility(d, grace_sec=VIS_RECHECK_SEC, now=None):
    """还没复查、且已过宽限期的顶层写操作（@ / 自发评论）。

    来源是 mention-log 与 write-log（它们是客观发出的记录）；复查结果单独落
    visibility-log，不回头改原账本（追加式，可追溯）。
    楼中楼（reply_to）不算：接口对所有人返回 0，查不出真假。
    """
    now = now or datetime.now()
    done = {(r.get("bv"), str(r.get("rpid"))) for r in visibility_log(d)}
    out = []
    for fname in ("mention-log.jsonl", "write-log.jsonl"):
        for r in _read_jsonl(d / fname):
            if r.get("kind") not in ("mentioned", "comment"):
                continue
            if r.get("reply_to"):
                continue
            rpid = r.get("rpid")
            if not rpid:
                continue
            key = (r.get("bv"), str(rpid))
            if key in done:
                continue
            try:
                age = (now - datetime.fromisoformat(str(r.get("ts")))).total_seconds()
            except Exception:  # noqa: BLE001
                continue
            if age < grace_sec:
                continue
            out.append({"bv": r.get("bv"), "rpid": str(rpid), "kind": r.get("kind"),
                        "age_min": int(age // 60)})
    return out


def soft_block_count(d, hours=SOFT_BLOCK_WINDOW_H):
    """最近 N 小时内「匿名不可见」的次数（滚动窗口，从 visibility-log 现算）。"""
    return sum(1 for r in visibility_log(d)
               if r.get("visible_anon") is False and _ago_h(r) < hours)


def fuse_if_soft_blocked(d, kind):
    """软拦累计到阈值就关掉对应开关，并留一条告警。返回当前窗口内次数。

    kind='mention' → mention.enabled；kind='comment' → write.comment.enabled。
    已经是关的就不重复写配置（避免每次都产生一份 bak）。
    """
    n = soft_block_count(d)
    if n < SOFT_BLOCK_THRESHOLD:
        return n
    cfg = read_config()
    if kind == "mention":
        already = not (cfg.get("mention") or {}).get("enabled", True)
    else:
        already = not ((cfg.get("write") or {}).get(kind) or {}).get("enabled", True)
    if not already:
        try:
            def _m(c):
                if kind == "mention":
                    c.setdefault("mention", {})["enabled"] = False
                else:
                    c.setdefault("write", {}).setdefault(kind, {})["enabled"] = False
                return c

            atomic_write_config(d, _m)
        except BaseException:  # noqa: BLE001 —— 熔断是降级路径，关不上也不能炸主流程
            pass
    _alert(d, f"阿瓦隆软拦：24 小时内 {n} 次匿名不可见 → 已关 {kind} 写开关，等本人来看")
    return n


def _alert(d, msg: str):
    """告警落盘（ALERTS.md，追加式）—— stderr 没人看，下一巡必须能读到。"""
    try:
        with (d / "ALERTS.md").open("a", encoding="utf-8") as fh:
            fh.write(f"- {time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:  # noqa: BLE001
        pass


def mention_log(d):
    """读 mentions 发出记录（带时间戳）。"""
    out = []
    f = d / "mention-log.jsonl"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except Exception:  # noqa: BLE001
                continue
    return out


def _ago_h(rec):
    try:
        return (datetime.now() - datetime.fromisoformat(str(rec.get("ts")))).total_seconds() / 3600
    except Exception:  # noqa: BLE001
        return 1e9