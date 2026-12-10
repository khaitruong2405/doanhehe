"""Open the real Tool widgets without starting workers or connecting to devices.
Run manually on Windows: python mang_chung/tests/smoke_tools_ui.py
"""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
for base in (ROOT,ROOT/'mang_chung',ROOT/'1_bat_tool'):
    sys.path.insert(0,str(base))
import json,os,socket,threading,tkinter as tk
from unittest.mock import patch

def no_connection(*args,**kwargs):
    raise AssertionError('GUI smoke must never contact a device')

def run(kind):
    os.environ['ADAS_CAMERA_PROFILE']=kind
    with patch.object(threading.Thread,'start',return_value=None), patch.object(socket.socket,'connect',side_effect=no_connection):
        if kind=='LDW':
            from hieu_chinh_va_day_lai.giao_dien_roi_dong import GiaoDienTichHop
            window=tk.Tk();window.withdraw();app=GiaoDienTichHop(window)
        elif kind=='FCW':
            from ung_dung.FCW.main import FCWWindow
            window=FCWWindow();window.withdraw();app=window
        elif kind=='LKA':
            from ung_dung.LKA.main import LKAWindow
            window=LKAWindow();window.withdraw();app=window
        elif kind=='WIFI':
            sys.path.insert(0,str(ROOT/'mang_chung'/'tools'))
            from tools.wifi_tool import WiFiTool
            window=tk.Tk();window.withdraw();app=WiFiTool(window)
        window.update_idletasks()
        assert window.winfo_exists()
        print(json.dumps({'tool':kind,'widgets':len(window.winfo_children()),'initialized':True,'device_io':'blocked','workers':'disabled'}),flush=True)
        # Do not invoke the normal close handler: it may send a vehicle command.
        window.destroy()
if __name__=='__main__':run(sys.argv[1])
