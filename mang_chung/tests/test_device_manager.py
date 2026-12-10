"""Offline tests: network discovery and confirmed-cache semantics; no hardware."""
import sys
from pathlib import Path
_TEST_ROOT = Path(__file__).resolve().parents[2]
for _base in (_TEST_ROOT, _TEST_ROOT / "mang_chung", _TEST_ROOT / "1_bat_tool"):
    if str(_base) not in sys.path: sys.path.insert(0, str(_base))
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adas_core import device_manager as dm


def network(ssid='TECNO', subnet='192.168.43'):
    return {'ssid':ssid,'ssid_hex':ssid.encode().hex(),'ip':subnet+'.2','network':subnet+'.0/24','interface':'Wi-Fi','prefix':24}


def device(role, ip, ident=None):
    return {'device':dm.TYPES[role],'ip':ip,'device_id':ident or role+'-id'}


def status(role, d, net, state='IDLE'):
    return {**d,'ssid':net['ssid'],'trial_state':state,'connected':True,'wifi_connected':True}


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache=Path(self.temp.name)/'devices.local.json'
        self.patcher=patch.object(dm,'CACHE',self.cache)
        self.patcher.start();self.addCleanup(self.patcher.stop)
        self.m=dm.DeviceManager();self.net=network()
        self.cam=device('camera','192.168.43.7');self.cyd=device('cyd','192.168.43.8')
        self.m._network(self.net)

    def discover(self, found, authenticated=None, net=None):
        net=net or self.net
        states={d['ip']:status(r,d,net) for r in dm.TYPES for d in found if d['device']==dm.TYPES[r]}
        if authenticated is not None: states=authenticated
        with patch.object(dm,'discover_devices',return_value=found),patch.object(dm,'current_network',return_value=net),patch.object(dm,'WiFiHTTPSClient') as client:
            client.side_effect=lambda role,ip: type('Client',(),{'get_status':lambda self:states[ip]})()
            self.m._discover(net,self.m.epoch,[r for r,v in self.m.endpoints.items() if not v],dict(self.m.revision))

    def test_confirmed_cache_only(self):
        devices={'camera':self.cam,'cyd':self.cyd}
        states={r:status(r,d,self.net) for r,d in devices.items()}
        dm.confirmed_cache(self.net,devices,states)
        original=self.cache.read_bytes()
        self.assertEqual(json.loads(original)['devices']['cyd']['ip'],self.cyd['ip'])
        self.assertNotIn('password',original.decode())
        states['cyd']['trial_state']='WAIT_CONFIRM'
        with self.assertRaises(RuntimeError):dm.confirmed_cache(self.net,devices,states)
        self.assertEqual(self.cache.read_bytes(),original)

    def test_independent_discovery_and_dhcp_change(self):
        self.discover([self.cyd]);self.assertEqual(self.m.snapshot()['cyd'],self.cyd['ip']);self.assertIsNone(self.m.snapshot()['camera'])
        self.discover([self.cam]);self.assertEqual(self.m.snapshot()['camera'],self.cam['ip'])
        rev=self.m.snapshot()['cyd_rev'];self.m.invalidate('cyd',self.cyd['ip'],rev)
        new=device('cyd','192.168.43.55');self.discover([new]);self.assertEqual(self.m.snapshot()['cyd'],new['ip']);self.assertGreater(self.m.snapshot()['cyd_rev'],rev)
        self.m.invalidate('cyd',self.cyd['ip'],rev);self.assertEqual(self.m.snapshot()['cyd'],new['ip'])

    def test_same_ip_reconnect_revision(self):
        self.discover([self.cyd]);before=self.m.snapshot();self.m.invalidate('cyd',self.cyd['ip'],before['cyd_rev']);self.discover([self.cyd]);after=self.m.snapshot()
        self.assertEqual(before['cyd'],after['cyd']);self.assertGreater(after['cyd_rev'],before['cyd_rev']);self.assertGreaterEqual(after['changed_at'],before['changed_at'])

    def test_network_change_clears_both_and_keeps_identity(self):
        self.discover([self.cam,self.cyd]);before=self.m.snapshot()
        new=network('Phong tro 379','192.168.1');self.m._network(new)
        self.assertIsNone(self.m.snapshot()['camera']);self.assertIsNone(self.m.snapshot()['cyd']);self.assertGreater(self.m.snapshot()['epoch'],before['epoch'])
        self.discover([device('cyd','192.168.1.9','wrong-id')],net=new);self.assertIsNone(self.m.snapshot()['cyd'])
        self.discover([device('cyd','192.168.1.196')],net=new);self.assertEqual(self.m.snapshot()['cyd'],'192.168.1.196')

    def test_reject_unconfirmed_or_ambiguous(self):
        self.discover([self.cyd,device('cyd','192.168.43.9','another')]);self.assertIsNone(self.m.snapshot()['cyd'])
        self.discover([self.cyd],{self.cyd['ip']:status('cyd',self.cyd,self.net,'WAIT_CONFIRM')});self.assertIsNone(self.m.snapshot()['cyd'])
        self.discover([self.cyd],{});self.assertIsNone(self.m.snapshot()['cyd'])

    def test_stale_discovery_cannot_publish(self):
        epoch=self.m.epoch;revs=dict(self.m.revision)
        self.m._network(network('Other','192.168.10'))
        with patch.object(dm,'discover_devices',return_value=[self.cyd]),patch.object(dm,'current_network',return_value=self.net),patch.object(self.m,'_authenticate',return_value=self.cyd):
            self.m._discover(self.net,epoch,['cyd'],revs)
        self.assertIsNone(self.m.snapshot()['cyd'])

    def test_monitor_stall_expires_endpoints(self):
        self.discover([self.cyd]);self.m.last_network_ok=time.monotonic()-11
        self.assertIsNone(self.m.snapshot()['cyd'])

    def test_cached_ip_is_revalidated(self):
        dm.confirmed_cache(self.net,{'camera':self.cam,'cyd':self.cyd},{'camera':status('camera',self.cam,self.net),'cyd':status('cyd',self.cyd,self.net)})
        self.m=dm.DeviceManager();self.m._network(self.net)
        new=device('cyd','192.168.43.55')
        with patch.object(dm,'check_device',return_value=None):self.discover([new])
        self.assertEqual(self.m.snapshot()['cyd'],new['ip'])

    def test_camera_firmware_without_health_id(self):
        cam = {**self.cam, 'device_id': None}
        mac = '1C:29:04:31:1B:A8'
        secure = {**status('camera',cam,self.net), 'mac':mac}
        self.discover([cam],{cam['ip']:secure})
        self.assertEqual(self.m.snapshot()['camera'],cam['ip'])
        self.assertEqual(self.m.pinned['camera'],mac.lower())
        with patch.object(dm,'current_network',return_value=self.net),patch.object(dm,'check_device',return_value=cam):
            self.m._cycle()
        self.assertEqual(self.m.snapshot()['camera'],cam['ip'])
        self.m.invalidate('camera',cam['ip'])
        self.discover([cam],{cam['ip']:{**secure,'mac':'00:11:22:33:44:55'}})
        self.assertIsNone(self.m.snapshot()['camera'])
        self.discover([cam],{cam['ip']:secure})
        self.assertEqual(self.m.snapshot()['camera'],cam['ip'])

    def test_camera_cache_uses_authenticated_mac(self):
        cam = {**self.cam, 'device_id': None}
        secure = {**status('camera',cam,self.net),'mac':'1C:29:04:31:1B:A8'}
        dm.confirmed_cache(self.net,{'camera':cam,'cyd':self.cyd},{'camera':secure,'cyd':status('cyd',self.cyd,self.net)})
        self.m=dm.DeviceManager();self.m._network(self.net)
        with patch.object(dm,'check_device',side_effect=lambda ip,source:cam if ip==cam['ip'] else self.cyd):
            self.discover([cam,self.cyd],{cam['ip']:secure,self.cyd['ip']:status('cyd',self.cyd,self.net)})
        self.assertEqual(self.m.snapshot()['camera'],cam['ip'])
        self.assertEqual(self.m.pinned['camera'],'1c:29:04:31:1b:a8')

    def test_missing_or_mismatched_authenticated_mac_rejected(self):
        cam = {**self.cam, 'device_id':None}
        secure = status('camera',cam,self.net)
        self.discover([cam],{cam['ip']:secure})
        self.assertIsNone(self.m.snapshot()['camera'])
        self.discover([cam],{cam['ip']:{**secure,'mac':'not-a-mac'}})
        self.assertIsNone(self.m.snapshot()['camera'])
        with self.assertRaises(RuntimeError):
            dm.verified_identity('camera',dict(cam,device_id='00:11:22:33:44:55'),dict(secure,mac='1c:29:04:31:1b:a8'))

if __name__=='__main__':unittest.main(verbosity=2)
