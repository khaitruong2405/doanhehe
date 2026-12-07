"""Unit tests for Tool 1 (LDW), Tool 2 (FCW), Tool 3 (LKA), and PerfCsvLogger."""
from collections import deque
import csv
from pathlib import Path
import sys
import tempfile
import unittest

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT.parent / "mang_chung"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import tool_launcher
from adas_core.perf_logger import CSV_HEADERS, PerfCsvLogger
from tool01_ldw.main import DEFAULTS as LDW_DEFAULTS, detect_lanes_ldw
from tool02_fcw.main import evaluate_fcw_risk
from tool03_lka.main import DEFAULTS as LKA_DEFAULTS, process_lka_lane


class TestToolsIsolation(unittest.TestCase):
    def test_launcher_modules(self):
        self.assertEqual(set(tool_launcher.MODULES.keys()), {"LDW", "FCW", "LKA"})

    def test_ldw_no_lane_on_blank(self):
        blank = np.zeros((240, 320, 3), dtype=np.uint8)
        _, info = detect_lanes_ldw(blank, LDW_DEFAULTS)
        self.assertEqual(info["state"], "NO_LANE")

    def test_ldw_center_lane(self):
        img = np.zeros((240, 320, 3), dtype=np.uint8)
        cv2.line(img, (70, 239), (120, 140), (255, 255, 255), 5)
        cv2.line(img, (250, 239), (200, 140), (255, 255, 255), 5)
        _, info = detect_lanes_ldw(img, LDW_DEFAULTS)
        self.assertEqual(info["state"], "CENTER")

    def test_fcw_risk_evaluation(self):
        state_safe, cnt_safe = evaluate_fcw_risk([(10, 10, 40, 40)], 320, 240)
        self.assertEqual((state_safe, cnt_safe), ("SAFE", 0))

        state_warn, cnt_warn = evaluate_fcw_risk([(120, 100, 200, 200)], 320, 240)
        self.assertEqual((state_warn, cnt_warn), ("WARNING", 1))

        state_danger, cnt_danger = evaluate_fcw_risk([(120, 100, 200, 200)], 320, 240, stm32_dist_cm=30.0)
        self.assertEqual((state_danger, cnt_danger), ("DANGER", 1))

    def test_lka_no_lane_on_blank(self):
        blank = np.zeros((240, 320, 3), dtype=np.uint8)
        _, _, _, info = process_lka_lane(blank, LKA_DEFAULTS, deque())
        self.assertFalse(info["valid"])

    def test_perf_csv_logger(self):
        with tempfile.TemporaryDirectory() as tmp:
            logger = PerfCsvLogger("LDW", log_dir=Path(tmp))
            logger.log(mode="video", proc_fps=30.0, infer_ms=12.5, min_interval_s=0.0)
            with logger.path.open("r", encoding="utf-8") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0], CSV_HEADERS)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1][1], "LDW")


if __name__ == "__main__":
    unittest.main()


class TestFCWFusion(unittest.TestCase):
    def test_radar_only(self):
        from tool02_fcw.risk import fuse
        self.assertEqual(fuse("SAFE",29),("WARNING","RADAR"))
        self.assertEqual(fuse("UNKNOWN",29),("WARNING","RADAR"))
    def test_both(self):
        from tool02_fcw.risk import fuse
        self.assertEqual(fuse("WARNING",29),("DANGER","VISION+RADAR"))
    def test_unknown(self):
        from tool02_fcw.risk import fuse
        self.assertEqual(fuse("SAFE")[0],"UNKNOWN")
        self.assertEqual(fuse("UNKNOWN",100)[0],"UNKNOWN")
    def test_clear(self):
        from tool02_fcw.risk import fuse
        self.assertEqual(fuse("SAFE",100)[0],"SAFE")
        self.assertEqual(fuse("SAFE",radar_clear=True)[0],"SAFE")


class TestLKAUiGeometry(unittest.TestCase):
    def test_tool1_image_geometry_reused(self):
        from tool03_lka.main import tinh_khung_anh
        self.assertEqual(tinh_khung_anh(800, 600, 320, 240, 'vua'), (0, 0, 800, 600))
        self.assertEqual(tinh_khung_anh(800, 600, 320, 240, 'goc'), (240, 180, 320, 240))

    def test_lka_baseline_unchanged(self):
        self.assertEqual(LKA_DEFAULTS['avg_frames'], 10)
        self.assertEqual(LKA_DEFAULTS['white_thr'], 160)
        self.assertEqual(LKA_DEFAULTS['top_w'], 55)
