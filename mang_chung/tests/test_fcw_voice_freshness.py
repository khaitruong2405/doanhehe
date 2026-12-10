import sys
from pathlib import Path
_TEST_ROOT = Path(__file__).resolve().parents[2]
for _base in (_TEST_ROOT, _TEST_ROOT / "mang_chung", _TEST_ROOT / "1_bat_tool"):
    if str(_base) not in sys.path: sys.path.insert(0, str(_base))
import unittest
from ung_dung.FCW.risk import fuse, radar_evidence
from adas_core.voice_listener import active_events, Arbitration

class TestFreshness(unittest.TestCase):
    def sample(self, **kw):
        return dict(dict(ecu_online=True, fcw_radar_fresh=True,
                         fcw_radar_age_ms=100, fcw_radar_cm=30,
                         fcw_radar_complete=True), **kw)
    def test_near_partial_and_aeb_off(self):
        d,c,k=radar_evidence(self.sample(fcw_radar_complete=False, adas={"aeb":False}))
        self.assertEqual(fuse("UNKNOWN",d,c,k),("WARNING","RADAR"))
    def test_stale_or_missing(self):
        for sample in ({}, self.sample(fcw_radar_age_ms=351),
                       self.sample(ecu_online=False), self.sample(fcw_radar_fresh=False)):
            self.assertEqual(radar_evidence(sample),(None,False,False))
        self.assertEqual(radar_evidence(self.sample(),251),(None,False,False))
    def test_no_target_and_partial_far(self):
        for dist,complete,expected in [(401,True,"SAFE"),(401,False,"UNKNOWN"),
                                       (100,False,"UNKNOWN"),(999,True,"UNKNOWN"),
                                       (100,True,"SAFE")]:
            self.assertEqual(fuse("SAFE",*radar_evidence(self.sample(fcw_radar_cm=dist,fcw_radar_complete=complete)))[0],expected)

class TestVoice(unittest.TestCase):
    def test_sources_and_priority(self):
        a=active_events(dict(voice_protocol=1,aeb_active=True,fcw_level=2,ldw_side=-1,lka_active=True))
        self.assertEqual(a,{"aeb","fcw","ldw_left","lka"})
        p=Arbitration()
        self.assertEqual(p.choose(a,"fcw"),"aeb")
        p.started("aeb")
        self.assertIsNone(p.choose(a))
        self.assertEqual(p.choose(a-{"aeb"}),"fcw")
    def test_clear_and_no_cross(self):
        self.assertEqual(active_events({"voice_protocol":1,"fcw_level":1}),{"fcw"})
        self.assertEqual(active_events({"voice_protocol":1,"ldw_side":1}),{"ldw_right"})
        self.assertEqual(active_events({"voice_protocol":1,"lka_active":True}),{"lka"})
        self.assertEqual(active_events({"alert_id":5}),set())
        p=Arbitration();p.started("fcw")
        self.assertIsNone(p.choose({"fcw"}))
        p.choose(set())
        self.assertEqual(p.choose({"fcw"}),"fcw")
