"""Local-only HTTP/1.1 tests. No CYD, no vehicle, no hardware."""
import http.client
import importlib
import json
from pathlib import Path
import sys
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parent/'payload'/'1_bat_tool'))
for name in ('hieu_chinh_va_day_lai','hieu_chinh_va_day_lai.hinh_anh',
             'hieu_chinh_va_day_lai.hinh_anh.murtaza_core'):
    if name not in sys.modules:
        m=types.ModuleType(name)
        m.__path__=[]
        m.DEFAULTS={}
        sys.modules[name]=m
from adas_core import cyd_transport, settings, lane_support

class Handler(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    seen=[]
    def log_message(self,*_):pass
    def do_GET(self):self.reply()
    def do_POST(self):self.reply()
    def reply(self):
        body=self.rfile.read(int(self.headers.get('Content-Length','0')))
        data=json.loads(body) if body else {}
        self.seen.append((self.path, self.client_address, data, self.headers.get('X-ADAS-Key')))
        status=200
        result={'ok':True}
        if self.path=='/slow':
            time.sleep(.22)
        elif self.path=='/reject':
            status=403
        elif self.path=='/oversized':
            result={'ok':True,'s':'x'*9000}
        elif self.path=='/api/car/assist_trim':
            if self.headers.get('X-ADAS-Key')!='test-key' or data.get('generation')!=42:
                status=403
            result=dict(ok=True,enabled=data.get('enabled'),valid=data.get('valid'),
                        trim=data.get('trim'),blocked=False,active=False,
                        cyd_cmd_left=0,cyd_cmd_right=0)
            if data.get('trim')==13:result['trim']=12
        raw=json.dumps(result).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(raw)))
        if self.path=='/close':
            self.send_header('Connection','close')
            self.close_connection=True
        self.end_headers()
        try:self.wfile.write(raw)
        except OSError:pass

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
    def setUp(self):
        Handler.seen.clear()
        self.t=cyd_transport.CydTransport()
        real=http.client.HTTPConnection
        port=self.server.server_port
        self.mock=patch.object(cyd_transport.http.client,'HTTPConnection',
                               side_effect=lambda host,unused,timeout:real('127.0.0.1',port,timeout=timeout))
        self.mock.start()
    def tearDown(self):
        self.t.close()
        self.mock.stop()
    def test_shared_connection_and_ack(self):
        settings.exchange('mock','/api/car/status',transport=self.t)
        settings.exchange('mock','/api/car/adas',{'feature':'lka'},'test-key',transport=self.t)
        r=lane_support.post('mock',True,True,7,token='test-key',generation=42,transport=self.t)
        self.assertEqual(r['trim'],7)
        self.assertEqual(self.t.reused,2)
        self.assertEqual(len(set(a[1] for a in Handler.seen)),1)
        self.assertEqual(Handler.seen[-1][2]['generation'],42)
    def test_timeout_no_replay(self):
        settings.exchange('mock','/api/car/status',transport=self.t)
        with self.assertRaises(TimeoutError):
            self.t.request('mock','POST','/slow','{}',timeout=.05,limit=1024)
        self.assertIsNone(self.t.conn)
        self.assertEqual(sum(a[0]=='/slow' for a in Handler.seen),1)
        settings.exchange('mock','/api/car/status',transport=self.t)
        self.assertEqual(self.t.opened,2)
    def test_http_rejection(self):
        with self.assertRaises(settings.CydHTTPError):
            settings.exchange('mock','/reject',transport=self.t)
        self.assertIsNone(self.t.conn)
    def test_ack_mismatch(self):
        with self.assertRaises(RuntimeError):
            lane_support.post('mock',True,True,13,token='test-key',generation=42,transport=self.t)
        self.assertIsNone(self.t.conn)
        self.assertEqual(len(Handler.seen),1)
    def test_oversized(self):
        with self.assertRaises(ValueError):
            settings.exchange('mock','/oversized',transport=self.t)
        self.assertIsNone(self.t.conn)
    def test_server_close(self):
        settings.exchange('mock','/close',transport=self.t)
        self.assertIsNone(self.t.conn)
        settings.exchange('mock','/api/car/status',transport=self.t)
        self.assertEqual(self.t.opened,2)
    def test_no_auto_rearm(self):
        s=settings.Settings()
        base=dict(ok=True,ready=True,ldw=True,lka=False,fcw=True,aeb=True,
                  ecu_online=True,protocol=2,boot=1,revision=1,lka_generation=10)
        s.accept(base,1.)
        s.accept(dict(base,lka=True,lka_generation=11),1.2)
        self.assertTrue(s.arm)
        s.accept(dict(base,lka=True,lka_generation=11),2.1)
        self.assertFalse(s.arm)
        s.accept(dict(base,lka=True,lka_generation=11),2.2)
        self.assertFalse(s.arm)

if __name__=='__main__':
    unittest.main(verbosity=2)
