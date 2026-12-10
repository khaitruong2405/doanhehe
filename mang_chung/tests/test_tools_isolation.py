"""Unit tests for Tool 1 (LDW), Tool 2 (FCW), Tool 3 (LKA), and PerfCsvLogger."""
import sys
from pathlib import Path
_TEST_ROOT = Path(__file__).resolve().parents[2]
for _base in (_TEST_ROOT, _TEST_ROOT / "mang_chung", _TEST_ROOT / "1_bat_tool"):
    if str(_base) not in sys.path: sys.path.insert(0, str(_base))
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
from ung_dung.LDW.main import DEFAULTS as LDW_DEFAULTS, detect_lanes_ldw
from ung_dung.FCW.main import evaluate_fcw_risk
from ung_dung.LKA.main import DEFAULTS as LKA_DEFAULTS, process_lka_lane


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
        from ung_dung.FCW.risk import fuse
        self.assertEqual(fuse("SAFE",29),("WARNING","RADAR"))
        self.assertEqual(fuse("UNKNOWN",29),("WARNING","RADAR"))
    def test_both(self):
        from ung_dung.FCW.risk import fuse
        self.assertEqual(fuse("WARNING",29),("DANGER","VISION+RADAR"))
    def test_unknown(self):
        from ung_dung.FCW.risk import fuse
        self.assertEqual(fuse("SAFE")[0],"UNKNOWN")
        self.assertEqual(fuse("UNKNOWN",100)[0],"UNKNOWN")
    def test_clear(self):
        from ung_dung.FCW.risk import fuse
        self.assertEqual(fuse("SAFE",100)[0],"SAFE")
        self.assertEqual(fuse("SAFE",radar_clear=True)[0],"SAFE")


class TestLKAUiGeometry(unittest.TestCase):
    def test_tool1_image_geometry_reused(self):
        from ung_dung.LKA.main import tinh_khung_anh
        self.assertEqual(tinh_khung_anh(800, 600, 320, 240, 'vua'), (0, 0, 800, 600))
        self.assertEqual(tinh_khung_anh(800, 600, 320, 240, 'goc'), (240, 180, 320, 240))

    def test_lka_baseline_unchanged(self):
        self.assertEqual(LKA_DEFAULTS['avg_frames'], 10)
        self.assertEqual(LKA_DEFAULTS['white_thr'], 160)
        self.assertEqual(LKA_DEFAULTS['top_w'], 55)


class TestLKATuning(unittest.TestCase):
    def test_defaults_preserve_old_trim(self):
        from ung_dung.LKA.main import calculate_trim
        for curve in (-250, -45, -37.4, -5, 0, 5, 5.1, 37.4, 45, 250):
            expected = 0 if abs(curve) <= 5.0 else int(max(-15, min(15, round(curve * 0.35))))
            self.assertEqual(calculate_trim(curve, {}), expected)

    def test_gain_deadband_and_max_trim(self):
        from ung_dung.LKA.main import calculate_trim
        cfg = {"gain": .10, "deadband": 8, "max_trim": 6}
        self.assertEqual(calculate_trim(8, cfg), 0)
        self.assertEqual(calculate_trim(30, cfg), 3)
        self.assertEqual(calculate_trim(-30, cfg), -3)
        self.assertEqual(calculate_trim(250, cfg), 6)
        self.assertEqual(calculate_trim(-250, cfg), -6)
        self.assertEqual(calculate_trim(250, dict(cfg, gain=0)), 0)
        self.assertEqual(calculate_trim(250, dict(cfg, max_trim=0)), 0)

    def test_invalid_saved_values(self):
        from ung_dung.LKA.main import normalized_tuning, calculate_trim
        self.assertEqual(normalized_tuning({"gain": "nan", "deadband": -5, "max_trim": 999}),
                         {"gain": .35, "deadband": 0, "max_trim": 15})
        self.assertEqual(normalized_tuning({"gain": "bad", "deadband": None}),
                         {"gain": .35, "deadband": 5, "max_trim": 15})
        self.assertEqual(calculate_trim(float("nan"), {}), 0)


class TestLKAPairedCenters(unittest.TestCase):
    def test_balanced_center_with_unequal_brightness_width(self):
        from ung_dung.LKA.main import paired_lane_centers
        mask = np.zeros((240,320), np.uint8)
        mask[:,55:65] = 255
        mask[:,250:270] = 255
        near, far = paired_lane_centers(mask)
        self.assertAlmostEqual(near[0], 159.5)
        self.assertAlmostEqual(far[0]-near[0], 0)

    def test_single_boundary_is_not_a_center(self):
        from ung_dung.LKA.main import paired_lane_centers
        mask = np.zeros((240,320), np.uint8)
        mask[:,250:260] = 255
        self.assertIsNone(paired_lane_centers(mask))

    def test_curved_pair_preserves_direction(self):
        from ung_dung.LKA.main import paired_lane_centers
        mask = np.zeros((240,320), np.uint8)
        for y in range(240):
            shift = (240-y)//8
            mask[y,40+shift:50+shift] = 255
            mask[y,240+shift:250+shift] = 255
        near, far = paired_lane_centers(mask)
        self.assertGreater(far[0]-near[0], 0)

    def test_applied_pwm_uses_only_fresh_stm32_fields(self):
        from ung_dung.LKA.main import applied_pwm
        status = {"ecu_online":True,"aeb_test_valid":True,"applied_left":-24,"applied_right":-30}
        self.assertEqual(applied_pwm(status),(-24,-30))
        self.assertEqual(applied_pwm(dict(status,applied_left=0,applied_right=0)),(0,0))
        self.assertIsNone(applied_pwm(dict(status,aeb_test_valid=False)))
        self.assertIsNone(applied_pwm(dict(status,ecu_online=False)))
        self.assertIsNone(applied_pwm(dict(status,applied_left=True)))
        self.assertIsNone(applied_pwm({"ecu_online":True,"manual_left":-30,"manual_right":-30}))


class TestLKAIndependentTracking(unittest.TestCase):
    def test_nonoverlapping_rows(self):
        from ung_dung.LKA.main import select_lane
        mask=np.zeros((240,320),np.uint8)
        for a,b in [(75,105),(170,195)]:
            mask[a:b,50:60]=255
        for a,b in [(108,155),(198,238)]:
            mask[a:b,250:260]=255
        # Independent contiguous traces with different visible endpoints.
        mask[75:195,50:60]=255
        mask[108:238,250:260]=255
        pair,state=select_lane(mask)
        self.assertEqual(state,"FULL")
        self.assertAlmostEqual(pair[0][0],154.5,places=1)

    def test_single_side_requires_recent_pair_and_calibration(self):
        from ung_dung.LKA.main import select_lane
        mask=np.zeros((240,320),np.uint8)
        mask[:,50:60]=255
        mask[:,250:260]=255
        tracker={}
        self.assertEqual(select_lane(mask,tracker,62.5)[1],"FULL")
        mask[:,250:260]=0
        self.assertEqual(select_lane(mask,tracker,0)[1],"LOST")
        self.assertEqual(select_lane(mask,tracker,62.5)[1],"LEFT_ONLY")
        tracker["stamp"]-=1
        self.assertEqual(select_lane(mask,tracker,62.5)[1],"LOST")

    def test_slew_and_limit(self):
        from ung_dung.LKA.main import slew_trim
        self.assertAlmostEqual(slew_trim(0,15,.15,15),1.8)
        self.assertAlmostEqual(slew_trim(8,-15,.15,15),6.2)
        self.assertEqual(slew_trim(8,15,.15,5),5)


class TestLKAAutoWidthAndOffset(unittest.TestCase):
    def test_auto_width_and_continuous_single_side(self):
        from ung_dung.LKA.main import select_lane
        from unittest.mock import patch
        mask=np.zeros((240,320),np.uint8)
        mask[:,50:60]=255
        mask[:,250:260]=255
        tracker={}
        with patch("ung_dung.LKA.main.time.monotonic",return_value=10.0):
            for _ in range(3):
                self.assertEqual(select_lane(mask,tracker,0)[1],"FULL")
        mask[:,250:260]=0
        for now in (10.4,10.8,11.2,11.6,12.0):
            with patch("ung_dung.LKA.main.time.monotonic",return_value=now):
                pair,state=select_lane(mask,tracker,0)
                self.assertEqual(state,"LEFT_ONLY")
                self.assertAlmostEqual(pair[0][0],154.5)
        self.assertEqual(tracker["full_stamp"],10.0)
        with patch("ung_dung.LKA.main.time.monotonic",return_value=13.1):
            self.assertEqual(select_lane(mask,tracker,0)[1],"LOST")

    def test_offset_correction(self):
        from ung_dung.LKA.main import steering_error, calculate_trim
        self.assertEqual(steering_error(0,18),9)
        self.assertGreater(calculate_trim(steering_error(0,18),{}),0)
        self.assertLess(calculate_trim(steering_error(0,-18),{}),0)
        self.assertEqual(steering_error(0,0),0)
