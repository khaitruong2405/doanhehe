p=Path('lka/hieu_chinh_va_day_lai/hinh_anh/thu_nhan_hinh_anh.py');s=p.read_text().replace('import http.client','import os\nimport http.client');s=s.replace("        hang_trang_thai.put(('ip', ip))",'''        from tools.wifi_https_client import WiFiHTTPSClient
        profile = os.environ.get('ADAS_CAMERA_PROFILE', 'LKA')
        expected = (640, 480, 10) if profile == 'FCW' else (320, 240, 15)
        buoc = 'Xác thực và chuyển profile camera ' + profile
        status = WiFiHTTPSClient('camera', ip).request('POST', '/api/camera/profile', {'profile': profile})
        if tuple(status.get(k) for k in ('width','height','quality')) != expected or not status.get('camera_ready'):
            raise RuntimeError('Profile camera chưa hợp lệ')
        hang_trang_thai.put(('ip', ip))''');s=s.replace('                bay_gio = time.monotonic()',"                if anh.size != expected[:2]:\n                    raise RuntimeError(f'JPEG sai kích thước: {anh.size}, cần {expected[:2]}')\n                bay_gio = time.monotonic()")
p.write_text(s)
p=Path('FCW/tool02_fcw/screen.py');s=p.read_text().replace('    ow,oh = (320,180) if aspect==\'16:9\' else OUTPUT_SIZE',"    ow = w\n    oh = round(w * 9 / 16) if aspect == '16:9' else round(w * 3 / 4)").replace('cv2.getPerspectiveTransform(p,dst),OUTPUT_SIZE)','cv2.getPerspectiveTransform(p,dst),(ow,oh))');p.write_text(s)
p=Path('FCW/tool02_fcw/benchmark.py');s=p.read_text().replace('1_bat_tool/hieu_chinh_va_day_lai','lka/hieu_chinh_va_day_lai').replace('frames.append(cv2.resize(frame,(320,240)))','frames.append(frame)');p.write_text(s)
