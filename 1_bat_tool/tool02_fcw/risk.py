"""FCW warning fusion. No actuation; radar range is not object association."""
import math
NEAR_CM=45.0
def fuse(vision, distance=None, radar_clear=False):
    valid=type(distance) in (int,float) and math.isfinite(distance) and 2<=distance<=400
    near=valid and distance<=NEAR_CM
    if vision=="WARNING":
        return ("DANGER","VISION+RADAR") if near else ("WARNING","VISION")
    if near:return "WARNING","RADAR"
    if vision=="UNKNOWN":return "UNKNOWN","VISION_UNAVAILABLE"
    if vision=="SAFE" and (valid or radar_clear):return "SAFE","NO_NEAR_RISK"
    return "UNKNOWN","RADAR_UNAVAILABLE"
