"""Validated Murtaza settings and CYD steering trim transport for ADAS Core."""
import http.client
import json
import math
from pathlib import Path
from hieu_chinh_va_day_lai.hinh_anh.murtaza_core import DEFAULTS

ROOT=Path(__file__).resolve().parents[2]
CFG=ROOT/'data_chay'/'cau_hinh' / 'murtaza_cfg.json'
def load_murtaza():
    cfg=dict(DEFAULTS)
    try:
        saved=json.loads(CFG.read_text(encoding='utf-8-sig'))
        if 'avg_frames' not in saved:
            alpha = float(saved.get('ema_alpha', 0))
            saved['avg_frames'] = max(1,min(20,round(2/alpha-1))) if 0 < alpha <= 1 else DEFAULTS['avg_frames']
        for k,lo,hi in [('top_w',20,95),('top_y',20,85),('bot_w',40,100),('bot_y',70,100),('white_thr',80,240),('avg_frames',1,20)]:
            x=int(saved[k])
            if not lo<=x<=hi:raise ValueError(k)
            cfg[k]=x
        if cfg['bot_y']-cfg['top_y']<2:raise ValueError('Warp ROI')
        # Tool 04 deliberately does not persist its filter toggle.
        cfg['tool01_filter']=bool(saved.get('tool01_filter',False))
        return cfg, True
    except (OSError,ValueError,KeyError,TypeError):
        return dict(DEFAULTS),False

def trim_for(obs, curve, curve_valid):
    # Positive offset = lane centre to the right of vehicle; positive trim turns right.
    if not obs.get('tracking_confirmed') or not curve_valid:return False,0
    e=obs.get('offset')
    if e is None or not math.isfinite(e) or not math.isfinite(curve):return False,0
    # Preserve existing Murtaza gain/deadband and cap; conservative offset gain.
    c=0 if abs(curve)<=5 else .35*curve
    p=0 if abs(e)<=.04 else 25*(e-math.copysign(.04,e))
    return True,int(max(-15,min(15,round(c+p))))

def post(host, enabled, valid, trim, *, token=None, generation=None, transport=None):
    headers = {'Content-Type':'application/json','Connection':'close'}
    if token:
        headers['X-ADAS-Key'] = token
    payload = json.dumps(dict(enabled=enabled,valid=valid,trim=trim,generation=generation))
    if transport is not None:
        status, body = transport.request(host, 'POST', '/api/car/assist_trim',
                                         payload, headers, timeout=.25, limit=2048)
    else:
        c=http.client.HTTPConnection(host,80,timeout=.25)
        try:
            c.request('POST','/api/car/assist_trim',payload,headers)
            r = c.getresponse()
            status, body = r.status, r.read(2049)
        finally:
            c.close()
    try:
        if status != 200:
            raise OSError(f'/api/car/assist_trim HTTP {status}')
        if len(body) > 2048:
            raise ValueError('CYD Assist ACK too large')
        d = json.loads(body)
        if (not isinstance(d, dict) or d.get('ok') is not True
                or d.get('enabled') is not enabled or d.get('valid') is not valid
                or type(d.get('trim')) is not int or d['trim'] != trim
                or type(d.get('active')) is not bool or type(d.get('blocked')) is not bool
                or any(type(d.get(k)) is not int or not -100 <= d[k] <= 100
                       for k in ('cyd_cmd_left', 'cyd_cmd_right'))):
            raise RuntimeError('CYD ACK mismatch')
        return d
    except Exception:
        if transport is not None:
            transport.close()
        raise
