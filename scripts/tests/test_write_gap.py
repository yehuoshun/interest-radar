"""写操作随机间隔：cooldown_jitter_sec 让间隔不是一个固定节拍。"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from bili_radar import gates as G


class TestWriteGapRandom(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        os.environ["INTERESTS_DIR"] = str(self.tmp)

    def tearDown(self):
        os.environ.pop("INTERESTS_DIR", None)

    def _log(self, seconds_ago):
        ts = (datetime.now() - timedelta(seconds=seconds_ago)).isoformat(timespec="seconds")
        (self.tmp / "write-log.jsonl").write_text(
            json.dumps({"ts": ts, "kind": "comment"}) + "\n", encoding="utf-8")

    def _cfg(self, lo, extra):
        (self.tmp / "config.json").write_text(json.dumps(
            {"write": {"cooldown_sec": lo, "cooldown_jitter_sec": extra}}), encoding="utf-8")

    def test_write_gap_reads_config(self):
        self._cfg(60, 300)
        self.assertEqual(G.write_gap(self.tmp), (60.0, 360.0))

    def test_write_gap_defaults_without_config(self):
        self.assertEqual(G.write_gap(self.tmp), (120.0, 120.0))

    def test_jitter_zero_is_fixed_interval(self):
        """不加随机时行为与旧版一致：只要 ≥ 下限就放行。"""
        self._log(150)
        G._write_cooldown(self.tmp, 120, 120)  # 不抛即过

    def test_jitter_can_block_beyond_lower_bound(self):
        """掷出的间隔大于 gap 时照样拦（这正是随机的作用）。"""
        self._log(150)
        with mock.patch.object(G.random, "uniform", return_value=300):
            with self.assertRaises(SystemExit) as cm:
                G._write_cooldown(self.tmp, 120, 400)
        self.assertEqual(cm.exception.code, 12)

    def test_jitter_passes_when_rolled_low(self):
        self._log(150)
        with mock.patch.object(G.random, "uniform", return_value=130):
            G._write_cooldown(self.tmp, 120, 400)

    def test_roll_stays_within_bounds(self):
        """掷随机数的区间必须是 [下限, 下限+随机]，不是别的。"""
        self._log(1000)
        with mock.patch.object(G.random, "uniform", return_value=150) as m:
            G._write_cooldown(self.tmp, 100, 200)
        self.assertEqual(m.call_args[0], (100, 200))


if __name__ == "__main__":
    unittest.main()
