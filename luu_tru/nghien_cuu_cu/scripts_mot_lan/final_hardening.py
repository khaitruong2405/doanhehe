from pathlib import Path
p=Path('lka/hieu_chinh_va_day_lai/hinh_anh/thu_nhan_hinh_anh.py');s=p.read_text(encoding='utf-8');s=s.replace("        from tools.wifi_https_client import WiFiHTTPSClient", "        while True:\n            try: hang_anh.get_nowait()\n            except Empty: break\n        hang_trang_thai.put(('camera_invalid', 'Đang chuyển profile camera'))\n        from tools.wifi_https_client import WiFiHTTPSClient");s=s.replace('    except Exception as loi:\n',"    except Exception as loi:\n        while True:\n            try: hang_anh.get_nowait()\n            except Empty: break\n        hang_trang_thai.put(('camera_invalid', str(loi)))\n");p.write_text(s,encoding='utf-8')
p=Path('FCW/tool02_fcw/main.py');s=p.read_text(encoding='utf-8').replace('                    if kind=="cyd_ip":DEFAULTS["cyd_host"]=value','''                    if kind=="cyd_ip":DEFAULTS["cyd_host"]=value
                    if kind=="camera_invalid":
                        self._epoch += 1
                        self._worker.discard_pending()
                        self._raw = self._last_result = self._screen_original = None
                        self._last_input_at = 0.
                        if mode == "real": self._net.submit(DEFAULTS["cyd_host"],self._epoch,0.,"UNKNOWN")''');p.write_text(s,encoding='utf-8')
p=Path('firmware/ESP_S3_CAMERA/main/camera_capture.c');s=p.read_text();s=s.replace('        if (frame) esp_camera_fb_return(frame);\n        if (i >= 3 && valid) {','        unsigned width = frame ? frame->width : 0, height = frame ? frame->height : 0;\n        if (frame) esp_camera_fb_return(frame);\n        if (i >= 3 && valid && sensor->status.quality == (vga ? 10 : 15)) {').replace('            s_width = vga ? 640 : 320;\n            s_height = vga ? 480 : 240;','            s_width = width;\n            s_height = height;');p.write_text(s)
