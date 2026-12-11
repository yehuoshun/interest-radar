"""阿瓦隆软拦：可见性复查账本 / 滚动窗口计数 / 软拦熔断。

来由（2026-12-12）：硬失败计数只认 API 非 0 code，而阿瓦隆拦人是 code=0、
评论「发成功」但别人看不到。这些用例全是纯本地账本逻辑，零网络。
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bili_radar import gates as G


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["INTERESTS_DIR"] = str(self.tmp)

    def tearDown(self):
        os.environ.pop("INTERESTS_DIR", None)

    def _append(self, fname, rec):
        with (self.tmp / fname).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def _write_mention(self, bv="BV1aa", rpid="100", mins_ago=60, kind="mentioned", **kw):
        ts = (datetime.now() - timedelta(minutes=mins_ago)).isoformat(timespec="seconds")
        self._append("mention-log.jsonl", {"ts": ts, "bv": bv, "rpid": rpid,
                                           "kind": kind, "visible_anon": None, **kw})

    def _write_visibility(self, vis, hours_ago=0, bv="BV1aa", rpid="100"):
        ts = (datetime.now() - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
        self._append("visibility-log.jsonl", {"ts": ts, "bv": bv, "rpid": rpid,
                                              "visible_anon": vis})


class TestPendingVisibility(_Base):
    def test_skips_within_grace_period(self):
        self._write_mention(mins_ago=5)
        self.assertEqual(G.pending_visibility(self.tmp, grace_sec=1800), [])

    def test_lists_after_grace_period(self):
        self._write_mention(mins_ago=45)
        todo = G.pending_visibility(self.tmp, grace_sec=1800)
        self.assertEqual(len(todo), 1)
        self.assertEqual(todo[0]["rpid"], "100")
        self.assertEqual(todo[0]["kind"], "mentioned")

    def test_skips_already_rechecked(self):
        self._write_mention(mins_ago=45)
        G.record_visibility(self.tmp, "BV1aa", "100", False)
        self.assertEqual(G.pending_visibility(self.tmp, grace_sec=1800), [])

    def test_skips_sub_reply(self):
        """楼中楼查不出真假（接口对所有人都返回 0）→ 不进复查队列。"""
        self._write_mention(mins_ago=45, kind="replied", reply_to="999")
        self.assertEqual(G.pending_visibility(self.tmp, grace_sec=1800), [])

    def test_includes_self_comment_from_write_log(self):
        ts = (datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds")
        self._append("write-log.jsonl", {"ts": ts, "kind": "comment", "bv": "BV2bb", "rpid": "200"})
        todo = G.pending_visibility(self.tmp, grace_sec=1800)
        self.assertEqual([t["rpid"] for t in todo], ["200"])

    def test_ignores_other_kinds(self):
        ts = (datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds")
        self._append("write-log.jsonl", {"ts": ts, "kind": "like", "bv": "BV2bb", "rpid": "200"})
        self.assertEqual(G.pending_visibility(self.tmp, grace_sec=1800), [])

    def test_no_logs_is_empty(self):
        self.assertEqual(G.pending_visibility(self.tmp), [])


class TestSoftBlockCount(_Base):
    def test_counts_only_false_within_window(self):
        self._write_visibility(False, hours_ago=1, rpid="1")
        self._write_visibility(False, hours_ago=2, rpid="2")
        self._write_visibility(True, hours_ago=3, rpid="3")
        self._write_visibility(None, hours_ago=3, rpid="4")
        self._write_visibility(False, hours_ago=30, rpid="5")  # 窗口外
        self.assertEqual(G.soft_block_count(self.tmp), 2)

    def test_empty(self):
        self.assertEqual(G.soft_block_count(self.tmp), 0)


class TestFuse(_Base):
    def _config(self, enabled=True, comment_enabled=True):
        (self.tmp / "config.json").write_text(json.dumps({
            "mention": {"enabled": enabled, "name": "某人"},
            "write": {"comment": {"enabled": comment_enabled}},
        }, ensure_ascii=False), encoding="utf-8")

    def _cfg(self):
        return json.loads((self.tmp / "config.json").read_text(encoding="utf-8"))

    def test_below_threshold_does_not_touch_config(self):
        self._config()
        self._write_visibility(False, rpid="1")
        self._write_visibility(False, rpid="2")
        self.assertEqual(G.fuse_if_soft_blocked(self.tmp, "mention"), 2)
        self.assertTrue(self._cfg()["mention"]["enabled"])
        self.assertFalse((self.tmp / "ALERTS.md").exists())

    def test_threshold_disables_and_alerts(self):
        self._config()
        for i in range(3):
            self._write_visibility(False, rpid=str(i))
        self.assertEqual(G.fuse_if_soft_blocked(self.tmp, "mention"), 3)
        self.assertFalse(self._cfg()["mention"]["enabled"])
        self.assertTrue(self._cfg()["write"]["comment"]["enabled"])
        self.assertIn("阿瓦隆", (self.tmp / "ALERTS.md").read_text(encoding="utf-8"))

    def test_threshold_disables_comment_kind(self):
        self._config()
        for i in range(3):
            self._write_visibility(False, rpid=str(i))
        G.fuse_if_soft_blocked(self.tmp, "comment")
        self.assertFalse(self._cfg()["write"]["comment"]["enabled"])
        self.assertTrue(self._cfg()["mention"]["enabled"])

    def test_already_disabled_does_not_rewrite_config(self):
        """已经是关的就不重复写配置（否则每次都留一份 bak）。"""
        self._config(enabled=False)
        for i in range(3):
            self._write_visibility(False, rpid=str(i))
        G.fuse_if_soft_blocked(self.tmp, "mention")
        self.assertFalse(self._cfg()["mention"]["enabled"])

    def test_missing_config_does_not_raise(self):
        """熔断是降级路径：没有 config.json 也不能炸主流程。"""
        for i in range(3):
            self._write_visibility(False, rpid=str(i))
        self.assertEqual(G.fuse_if_soft_blocked(self.tmp, "mention"), 3)


class TestRecordVisibility(_Base):
    def test_appends_record(self):
        rec = G.record_visibility(self.tmp, "BV1aa", 123, True)
        self.assertEqual(rec["rpid"], "123")
        self.assertTrue(rec["visible_anon"])
        lines = (self.tmp / "visibility-log.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["bv"], "BV1aa")

    def test_recheck_appends_second_line(self):
        """同一 rpid 复查两次都保留（追加式，不覆盖历史）。"""
        G.record_visibility(self.tmp, "BV1aa", "1", False)
        G.record_visibility(self.tmp, "BV1aa", "1", True)
        self.assertEqual(len(G.visibility_log(self.tmp)), 2)


if __name__ == "__main__":
    unittest.main()
