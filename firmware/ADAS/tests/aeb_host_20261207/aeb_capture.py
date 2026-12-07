#!/usr/bin/env python3
"""Read-only AEB telemetry capture. Never sends motion or keep commands."""
import argparse,csv,ipaddress,json,time,urllib.request
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument("ip",help="IPv4 address of local Web CYD")
p.add_argument("--duration",type=float,default=30)
p.add_argument("--interval",type=float,default=.25)
p.add_argument("--out",type=Path,default=Path("aeb_telemetry.csv"))
a=p.parse_args()
ip=ipaddress.IPv4Address(a.ip)
if not ip.is_private or ip.is_loopback or a.duration<=0 or a.interval<.2:
    p.error("Use local IPv4, duration >0, interval >=0.2 s")
url=f"http://{ip}/api/car/status"
cols=["pc_monotonic_s","ecu_online","state","stop_reason","detail","target_pwm","hybrid","test_valid","applied_left","applied_right","sensor","sample_ms","distance_cm","closing_mm_s","relative_ms","stationary_ms","error"]
diag_fields=["seq","mask","tick","effective_cm","stored_cm","raw_cm","status","echo_us","age_ms","attempts","valid_samples","no_rise","no_fall"]
cols += ["radar_filtered_cm","http_rtt_ms"]+[kind+"_"+field for kind in ("live","fault") for field in diag_fields]
def diag_row(d,kind,index):
    try:
        row=d["radar_diag"][kind][index]
        if isinstance(row,list) and len(row)==len(diag_fields):
            return row
    except (KeyError,IndexError,TypeError):
        pass
    return [""]*len(diag_fields)
begin=time.monotonic()
with a.out.open("x",newline="",encoding="utf-8") as f:
    w=csv.writer(f);w.writerow(cols)
    while time.monotonic()-begin<a.duration:
        t=time.monotonic()
        try:
            with urllib.request.urlopen(url,timeout=.4) as response:
                d=json.load(response)
            if not d.get("ok") or len(d.get("ttc",[]))!=3:
                raise ValueError("Missing TTC fields")
            rtt=(time.monotonic()-t)*1000
            for index,(name,row) in enumerate(zip(("LEFT","RIGHT","CENTER"),d["ttc"])):
                distance,closing,relative,stationary,stamp=row
                w.writerow([t-begin,d.get("ecu_online"),d.get("aeb_test_state"),d.get("auto_stop_reason"),d.get("aeb_test_detail"),d.get("aeb_test_pwm"),d.get("aeb_ttc_actuation"),d.get("aeb_test_valid"),d.get("applied_left"),d.get("applied_right"),name,stamp,distance,closing,relative,stationary,"",d.get("radar_"+name.lower()+"_cm"),rtt]+diag_row(d,0,index)+diag_row(d,1,index))
        except (OSError,ValueError,TypeError) as e:
            w.writerow([t-begin]+[""]*15+[str(e)]+[""]*(len(cols)-17))
        f.flush()
        time.sleep(max(0,a.interval-(time.monotonic()-t)))
