"""One-off hardware validation before the web starts polling CYD. No UART commands."""
import argparse
import ipaddress
import json
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import Request, ProxyHandler, build_opener

ROOT=Path(__file__).resolve().parents[1]
opener=build_opener(ProxyHandler({}))


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--ip',required=True)
    args=parser.parse_args()
    ip=ipaddress.IPv4Address(args.ip)
    assert ip.is_private and not ip.is_loopback
    base='http://'+str(ip)
    token=json.loads((ROOT.parent/'web/gateway.local.json').read_text(encoding='utf-8'))['token']

    def health():
        with opener.open(base+'/health',timeout=3) as r:
            return json.load(r)

    def post(data,key=None):
        headers={'Content-Type':'application/json'}
        if key is not None:headers['X-ADAS-Key']=key
        with opener.open(Request(base+'/api/server/status',data=json.dumps(data).encode(),headers=headers),timeout=3) as r:
            return json.load(r)

    before=health()
    assert before['device']=='esp32-cyd' and before['firmware']=='cyd-adas-idf-v1'
    codes=[]
    for data,key,wanted in [({'protocol':1,'camera_online':False},None,403),
                            ({'protocol':1,'camera_online':False},'wrong-key',403),
                            ({'protocol':1,'camera_online':'false'},token,400)]:
        try:
            post(data,key)
            raise AssertionError('Invalid packet was accepted')
        except HTTPError as e:
            assert e.code==wanted
            codes.append(e.code); e.close()
    assert post({'protocol':1,'camera_online':False},token)=={'ok':True}
    live=health()
    assert live['server_online'] and live['camera_known'] and live['camera_online'] is False
    time.sleep(7)
    expired=health()
    assert not expired['server_online'] and not expired['camera_known']
    report={'base':base,'before':before,'live':live,'expired':expired,
            'rejected_statuses':codes,'checks':'Identity, pairing, payload validation, actual camera offline, 6-second expiry',
            'note':'CYD Wi-Fi/HTTP validation only; no STM32/UART or AI forwarding verified.'}
    destination=ROOT/'build/verification/hardware-link.json'
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
