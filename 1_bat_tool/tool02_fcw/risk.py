"""FCW warning fusion. No actuation; radar range is not object association."""
import math
NEAR_CM=45.0
def fuse(vision, distance=None, radar_clear=False, radar_complete=True):
    valid=type(distance) in (int,float) and math.isfinite(distance) and 2<=distance<=400
    near=valid and distance<=NEAR_CM
    if vision=="WARNING":
        return ("DANGER","VISION+RADAR") if near else ("WARNING","VISION")
    if near:return "WARNING","RADAR"
    if vision=="UNKNOWN":return "UNKNOWN","VISION_UNAVAILABLE"
    if vision=="SAFE" and radar_complete and (valid or radar_clear):return "SAFE","NO_NEAR_RISK"
    return "UNKNOWN","RADAR_UNAVAILABLE"


def radar_evidence(data, request_ms=0):
    """FCW-only RADAR snapshot. Old firmware or stale/partial scans fail unknown."""
    age = data.get("fcw_radar_age_ms")
    fresh = (data.get("ecu_online") is True and
             data.get("fcw_radar_fresh") is True and
             type(age) is int and 0 <= age and age + request_ms <= 350)
    if not fresh:
        return None, False, False
    d = data.get("fcw_radar_cm")
    complete = data.get("fcw_radar_complete") is True
    if type(d) in (int, float) and math.isfinite(d) and 2 <= d <= 400:
        return float(d), False, complete
    if type(d) is int and d == 401 and complete:
        return None, True, True
    return None, False, False
