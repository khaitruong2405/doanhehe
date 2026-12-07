#!/usr/bin/env python3
"""Read-only four-mode radar bench capture; legacy CYD RDIAG transport."""
import argparse
import csv
from datetime import datetime
import ipaddress
import json
from statistics import median
import time
import urllib.request
from pathlib import Path

TAG = 0x49530000
FINAL = 0x100
MODES = {1: ("LEFT_ONLY", 1), 2: ("CENTER_ONLY", 4),
         3: ("RIGHT_ONLY", 2), 4: ("ALL", 7)}
SENSORS = ("LEFT", "RIGHT", "CENTER")
FIELDS = ("seq", "mask", "tick_ms", "effective_cm", "stored_cm", "raw_cm",
          "status", "echo_us", "outside", "attempts", "valid", "no_rise", "no_fall")

def decode(index, row):
    if not isinstance(row, list) or len(row) != len(FIELDS):
        return None
    if any(type(v) is not int or v < 0 for v in row):
        return None
    seq, mask = row[:2]
    if seq & ~0x107 != TAG:
        return None
    stage = seq & 7
    if stage not in MODES or mask != MODES[stage][1]:
        return None
    d = dict(zip(FIELDS, row))
    enabled = bool(mask & (1 << index))
    d.update(stage=stage, mode=MODES[stage][0], sensor=SENSORS[index],
             enabled=int(enabled), final=int(bool(seq & FINAL)),
             status_label=("DISABLED" if not enabled else
                           {0:"OK",1:"STUCK_HIGH",2:"NO_RISE",3:"NO_FALL",
                            4:"SHORT",5:"OUTSIDE"}.get(d["status"],"UNKNOWN")))
    return d

def summary(d):
    n = d["attempts"]
    other = n - sum(d[k] for k in ("valid","outside","no_rise","no_fall"))
    if other < 0 or (not d["enabled"] and n != 0) or (d["enabled"] and n == 0):
        raise ValueError("inconsistent final counters: "+str(d))
    return {k:d[k] for k in ("stage","mode","sensor","enabled","attempts","valid",
                             "outside","no_rise","no_fall","tick_ms")} | {
        "other_invalid":other, "valid_pct":round(d["valid"]*100/n,2) if n else "",
        "outside_pct":round(d["outside"]*100/n,2) if n else ""}

def default_output():
    root = Path(__file__).resolve().parents[4]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return root / "data_chay" / "du_lieu_kiem_thu" / "radar_isolation" / f"radar_isolation_{stamp}.csv"

def pwm_context(data):
    return {k:data.get(k) for k in ("ecu_online","aeb_test_valid","aeb_test_state",
                                  "applied_left","applied_right","aeb_test_pwm",
                                  "rx_frames","invalid_frames")}

def require_zero_pwm(data):
    """Reject missing/stale/malformed telemetry; abort on reported fresh nonzero PWM."""
    ctx = pwm_context(data)
    if ctx["aeb_test_valid"] is not True:
        raise ValueError("fresh zero-PWM telemetry required: "+json.dumps(ctx))
    values = (ctx["applied_left"],ctx["applied_right"])
    if any(type(v) is int and v != 0 for v in values):
        raise RuntimeError("NONZERO PWM: disconnect motor supply immediately; "+json.dumps(ctx))
    if any(type(v) is not int for v in values):
        raise ValueError("missing or malformed PWM telemetry: "+json.dumps(ctx))

def startup_ready(data):
    """Require fresh early-boot live rows before accepting any tagged session."""
    if not data.get("ecu_online"):
        return False
    try:
        require_zero_pwm(data)
        live, tagged = data["radar_diag"]
        if len(live) != 3 or len(tagged) != 3:
            return False
        if any(decode(i, row) is not None for i, row in enumerate(tagged)):
            return False
        if any(not isinstance(row, list) or len(row) != 13 or
               row[0] != 0 or row[1] != 0 or type(row[2]) is not int
               for row in live):
            return False
        ticks = [row[2] for row in live]
        return 0 < min(ticks) <= max(ticks) < 15000 and max(ticks)-min(ticks) <= 1200
    except (KeyError, TypeError, ValueError, IndexError, RuntimeError):
        return False

class BootClock:
    """Independent PC monotonic anchor and two-channel live tick consensus.

    Tolerances apply ONLY to diagnostic transport, never to motor/radar safety.
    Legacy CYD live cache expires at 1500 ms; final snapshot is frozen for 3 s.
    """
    LIVE_WINDOW_MS = 2500
    FINAL_WINDOW_MS = 4500
    CONSENSUS_MS = 1500

    def __init__(self, pc_s, live):
        self.pc_s = pc_s
        self.tick = self.last_live = median(row[2] for row in live)

    def check_live(self, pc_s, live):
        predicted = self.tick + 1000 * (pc_s-self.pc_s)
        ticks = sorted(row[2] for row in live
                       if isinstance(row,list) and len(row)==13
                       and row[0]==row[1]==0 and type(row[2]) is int
                       and 0<=row[2]<=0xffffffff)
        plausible = [x for x in ticks if abs(x-predicted)<=self.LIVE_WINDOW_MS]
        if len(plausible)>=2 and plausible[-1]-plausible[0]<=self.CONSENSUS_MS:
            current = median(plausible)
            if current < self.last_live-self.CONSENSUS_MS:
                raise RuntimeError("STM32 live clock reset/regression confirmed")
            self.last_live = max(self.last_live,current)
            return current
        older = [x for x in ticks if x < self.last_live-self.CONSENSUS_MS
                 and x < predicted-self.LIVE_WINDOW_MS]
        if any(b-a<=self.CONSENSUS_MS for a,b in zip(older,older[1:])):
            raise RuntimeError("STM32 live clock reset/regression confirmed by multiple channels")
        raise ValueError(f"live clock consensus unavailable: ticks={ticks}, expected={predicted:.0f}")

    def check_tagged(self, pc_s, current, d, previous):
        tick = d["tick_ms"]
        predicted = self.tick + 1000*(pc_s-self.pc_s)
        past = self.FINAL_WINDOW_MS if d["final"] else self.LIVE_WINDOW_MS
        if not (predicted-past<=tick<=predicted+self.LIVE_WINDOW_MS and
                current-past<=tick<=current+self.CONSENSUS_MS):
            raise ValueError(f"rejected timestamp outlier: {d['sensor']} tick={tick}, live={current:.0f}, expected={predicted:.0f}")
        if previous is not None:
            if tick < previous["tick_ms"]:
                raise ValueError(f"rejected out-of-order snapshot: {d['sensor']} {previous['tick_ms']} -> {tick}")
            if previous["stage"]==d["stage"]:
                if previous["final"] and not d["final"]:
                    raise ValueError("rejected live snapshot after final")
                if any(d[k]<previous[k] for k in ("attempts","valid","outside","no_rise","no_fall")):
                    raise ValueError(f"rejected counter regression: {d['sensor']}")
        # Completed counters cannot exceed attempts; one echo can be in flight.
        n=d["attempts"]
        if (sum(d[k] for k in ("valid","outside","no_rise","no_fall"))>n
                or (not d["enabled"] and n!=0)
                or n>(430 if d["sensor"]=="CENTER" else 215)):
            raise ValueError(f"rejected impossible counters: {d['sensor']} attempts={n}")
        if d["final"]:
            summary(d)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("ip")
    p.add_argument("--out",type=Path,default=None,help="Default: repository data_chay/du_lieu_kiem_thu/radar_isolation/<timestamp>.csv")
    p.add_argument("--timeout",type=float,default=300)
    p.add_argument("--interval",type=float,default=.2)
    a=p.parse_args()
    ip=ipaddress.IPv4Address(a.ip)
    if not ip.is_private or ip.is_loopback or a.interval<.2 or a.timeout<=0:
        p.error("local IPv4, interval >=0.2, positive timeout required")
    a.out = a.out if a.out is not None else default_output()
    a.out.parent.mkdir(parents=True,exist_ok=True)
    sum_path=a.out.with_suffix(".summary.csv")
    if sum_path.exists():
        p.error("summary already exists")
    url=f"http://{ip}/api/car/status"
    keys=("pc_s","stage","mode","sensor","enabled","final","status_label",
          *FIELDS,"http_rtt_ms","applied_left","applied_right","live_age_ms","error")
    finals={}
    expected=1
    seen_live=set()
    last_rows={}
    clock=None
    begin=time.monotonic()
    armed=False
    print("Output:",a.out,flush=True)
    print("Waiting for fresh boot warmup. Reset F103 BEFORE launch; do not reset during capture.",flush=True)
    with a.out.open("x",newline="",encoding="utf-8") as f:
        writer=csv.DictWriter(f,fieldnames=keys)
        writer.writeheader()
        while time.monotonic()-begin<a.timeout and expected<=4:
            t=time.monotonic()
            try:
                with urllib.request.urlopen(url,timeout=.6) as response:
                    data=json.load(response)
                if not data.get("ok") or not data.get("ecu_online"):
                    raise ValueError("ECU offline")
                require_zero_pwm(data)
                if not armed:
                    if startup_ready(data):
                        armed=True
                        clock=BootClock(t,data["radar_diag"][0])
                        print("Fresh boot warmup confirmed; do not reset F103.",flush=True)
                    else:
                        raise ValueError("waiting for fresh boot warmup (reset before launching)")
                current=clock.check_live(t,data["radar_diag"][0])
                for i,row in enumerate(data["radar_diag"][1]):
                    d=decode(i,row)
                    if d is None or d["stage"]!=expected:
                        continue
                    try:
                        clock.check_tagged(t,current,d,last_rows.get(i))
                    except ValueError as e:
                        writer.writerow(d|{"pc_s":round(t-begin,3),"error":str(e)})
                        continue
                    if not d["final"]:
                        seen_live.add((expected,i))
                    if (expected,i) not in seen_live:
                        continue
                    last_rows[i]=d
                    live=data["radar_diag"][0][i]
                    # The legacy live age belongs to a different frame; do not
                    # mix it with the frozen snapshot or a different tick.
                    age=live[8] if isinstance(live,list) and len(live)==13 and live[2]==d["tick_ms"] and not d["final"] else ""
                    writer.writerow(d|{"pc_s":round(t-begin,3),
                        "http_rtt_ms":round((time.monotonic()-t)*1000,2),
                        "applied_left":data["applied_left"],"applied_right":data["applied_right"],
                        "live_age_ms":age})
                    if d["final"]:
                        summary(d)
                        finals[expected,i]=d
                if all((expected,i) in finals for i in range(3)):
                    ticks={finals[expected,i]["tick_ms"] for i in range(3)}
                    if len(ticks)!=1:
                        writer.writerow({"pc_s":round(t-begin,3),"error":
                            f"incoherent final snapshot; awaiting retransmission: {sorted(ticks)}"})
                    else:
                        print(f"{MODES[expected][0]} complete",flush=True)
                        expected+=1
            except RuntimeError as e:
                writer.writerow({"pc_s":round(t-begin,3),"error":str(e)})
                f.flush()
                raise
            except (OSError,ValueError,KeyError,TypeError,IndexError) as e:
                writer.writerow({"pc_s":round(t-begin,3),"error":str(e)})
            f.flush()
            if not armed and time.monotonic()-begin>=20:
                raise SystemExit("INCOMPLETE: no early boot warmup observed; reset F103, wait 3 seconds, launch promptly. Raw CSV preserved.")
            time.sleep(max(0,a.interval-(time.monotonic()-t)))
    if expected!=5:
        raise SystemExit(f"INCOMPLETE: {expected-1}/4 modes; raw CSV preserved; no summary")
    rows=[summary(finals[stage,i]) for stage in MODES for i in range(3)]
    with sum_path.open("x",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader();w.writerows(rows)
    print("Complete:",a.out,sum_path)

if __name__=="__main__":
    main()
