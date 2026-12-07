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
