import unittest
from radar_isolation import TAG, FINAL, decode, summary, startup_ready, default_output, require_zero_pwm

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
    def test_startup_requires_fresh_untagged_warmup(self):
        live=[[0,0,5000+i*100]+[0]*10 for i in range(3)]
        data={"ecu_online":True,"aeb_test_valid":True,"applied_left":0,
              "applied_right":0,"radar_diag":[live,[None]*3]}
        self.assertTrue(startup_ready(data))
        data["radar_diag"][1][0]=[TAG|1,1,17000]+[0]*10
        self.assertFalse(startup_ready(data))
        data["radar_diag"][1][0]=None
        live[0][2]=22000
        self.assertFalse(startup_ready(data))
        live[0][2]=5000
        data["aeb_test_valid"]=False
        self.assertFalse(startup_ready(data))
        data["aeb_test_valid"]=True
        data["applied_left"]=1
        self.assertFalse(startup_ready(data))
    def test_default_output_directory(self):
        p=default_output()
        self.assertEqual(p.parent.parts[-3:],("data_chay","du_lieu_kiem_thu","radar_isolation"))
        self.assertTrue(p.name.startswith("radar_isolation_"))
        self.assertEqual(p.suffix,".csv")
    def test_pwm_guard(self):
        d={"ecu_online":True,"aeb_test_valid":True,"applied_left":0,"applied_right":0}
        require_zero_pwm(d)
        for invalid in (None,"0",False,0.0):
            with self.assertRaisesRegex(ValueError,"missing or malformed"):
                require_zero_pwm(d|{"applied_left":invalid})
        for actual in (-50,50):
            with self.assertRaisesRegex(RuntimeError,"NONZERO PWM.*applied_left"):
                require_zero_pwm(d|{"applied_left":actual})
        with self.assertRaises(RuntimeError):
            require_zero_pwm(d|{"applied_left":None,"applied_right":1})
        with self.assertRaisesRegex(ValueError,"fresh zero-PWM"):
            require_zero_pwm(d|{"aeb_test_valid":False})
    def test_inconsistent_counts(self):
        d=decode(0,[TAG|FINAL|1,1,100,999,999,401,5,47000,10,2,0,0,0])
        with self.assertRaises(ValueError): summary(d)

if __name__=="__main__":
    unittest.main()
