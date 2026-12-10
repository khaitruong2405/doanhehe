import sys
from pathlib import Path
_TEST_ROOT = Path(__file__).resolve().parents[2]
for _base in (_TEST_ROOT, _TEST_ROOT / "mang_chung", _TEST_ROOT / "1_bat_tool"):
    if str(_base) not in sys.path: sys.path.insert(0, str(_base))
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from PIL import Image
from hieu_chinh_va_day_lai.hinh_anh.ldw_live import analyze_frame, classify_ground

class TestLDWMetric(unittest.TestCase):
    def test_missing_calibration(self):
        self.assertEqual(analyze_frame(Image.new("RGB",(320,240)),{},None,None,140)[1]["reason"],"CALIBRATION_REQUIRED")
    def test_wrong_resolution(self):
        self.assertEqual(analyze_frame(Image.new("RGB",(320,240)),{},{"size":[480,320]},{"size":[320,240]},140)[1]["reason"],"CALIBRATION_SIZE_MISMATCH")
    def test_no_near_evidence(self):
        a=np.array([[-13.5,12],[-13.5,13],[-13.5,14]])
        b=a.copy();b[:,0]=13.5
        self.assertEqual(classify_ground(a,b,np.ones(3,dtype=bool),{"near_cm":0,"depth_cm":17})[0],"LOST")

    def test_near_reason(self):
        a=np.array([[-13.5,12],[-13.5,13],[-13.5,14]])
        b=a.copy();b[:,0]=13.5
        state,diag=classify_ground(a,b,np.ones(3,dtype=bool),{"near_cm":0,"depth_cm":17})
        self.assertEqual(state,"LOST")
        self.assertEqual(diag["reason"],"NEAR_EVIDENCE_TOO_FAR")


from hieu_chinh_va_day_lai.hinh_anh.ldw_live import classify_roi_sides, analyze_roi_frame, Confirm

class TestLDWROI(unittest.TestCase):
    def test_two_sides(self):
        self.assertEqual(classify_roi_sides((.2,.9),(.8,.9),.4,.95)[0],"OK")
    def test_one_side(self):
        for a,b in [((.2,.9),None),(None,(.8,.9))]:
            self.assertEqual(classify_roi_sides(a,b,.4,.95)[0],"OK")
    def test_departure_with_one_side(self):
        self.assertEqual(classify_roi_sides((.43,.9),None,.4,.95)[0],"LEFT")
        self.assertEqual(classify_roi_sides(None,(.57,.9),.4,.95)[0],"RIGHT")
    def test_distant_only_no_warning(self):
        self.assertEqual(classify_roi_sides((.43,.6),None,.4,.95)[0],"OK")
    def test_no_sides(self):
        self.assertEqual(classify_roi_sides(None,None,.4,.95)[0],"LOST")
    def test_blank_frame_without_metric(self):
        roi={"lan":[(.2,.4),(.8,.4),(.95,.95),(.05,.95)]}
        self.assertEqual(analyze_roi_frame(Image.new("RGB",(320,240)),roi,None,None,73)[0],"LOST")
    def test_warning_confirmation(self):
        c=Confirm()
        self.assertEqual(c.update("RIGHT",1.0),"PENDING")
        self.assertEqual(c.update("RIGHT",1.07),"PENDING")
        self.assertEqual(c.update("RIGHT",1.14),"RIGHT")
        self.assertEqual(c.update("OK",1.18),"OK")

    def test_center_offset_left(self):
        state,diag=classify_roi_sides((.32,.9),(.82,.9),.4,.95)
        self.assertEqual(state,"LEFT")
        self.assertLess(diag["offset_ratio"],0)
    def test_center_offset_right(self):
        state,diag=classify_roi_sides((.18,.9),(.68,.9),.4,.95)
        self.assertEqual(state,"RIGHT")
        self.assertGreater(diag["offset_ratio"],0)
    def test_center_offset_small(self):
        self.assertEqual(classify_roi_sides((.24,.9),(.79,.9),.4,.95)[0],"OK")
    def test_no_offset_from_different_rows(self):
        state,diag=classify_roi_sides((.32,.85),(.82,.9),.4,.95)
        self.assertEqual(state,"OK")
        self.assertNotIn("offset_ratio",diag)
