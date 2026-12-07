import unittest
from radar_isolation import TAG, FINAL, decode, summary

class TestIsolation(unittest.TestCase):
    def test_modes_and_counters(self):
        for stage,mask in ((1,1),(2,4),(3,2),(4,7)):
            for i in range(3):
                on=bool(mask & (1<<i))
                row=[TAG|FINAL|stage,mask,12345,999,999,401,5,47000,3,10,6,1,0] if on else [TAG|FINAL|stage,mask,12345,999,999,999,2,0,0,0,0,0,0]
                d=decode(i,row)
                self.assertEqual(d["enabled"],int(on))
                s=summary(d)
                self.assertEqual(s["valid_pct"],60.0 if on else "")
                if not on: self.assertEqual(d["status_label"],"DISABLED")
    def test_reject_real_fault_or_wrong_mask(self):
        self.assertIsNone(decode(0,[1,1]+[0]*11))
        self.assertIsNone(decode(0,[TAG|2,1]+[0]*11))
        self.assertIsNone(decode(0,None))
    def test_inconsistent_counts(self):
        d=decode(0,[TAG|FINAL|1,1,100,999,999,401,5,47000,10,2,0,0,0])
        with self.assertRaises(ValueError): summary(d)

if __name__=="__main__":
    unittest.main()
