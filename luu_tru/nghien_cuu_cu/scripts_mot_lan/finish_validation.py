from pathlib import Path
p=Path('firmware/ESP_S3_CAMERA/main/CMakeLists.txt');s=p.read_text().replace('${CMAKE_CURRENT_LIST_DIR}/../..','${CMAKE_CURRENT_LIST_DIR}/../../../mang_chung');p.write_text(s)
p=Path('FCW/tool02_fcw/benchmark.py');s=p.read_text().replace('root/"lka/hieu_chinh_va_day_lai/yolo/Model/autonomous_vehicle.pt"','Path(__file__).resolve().parent/"model/yolo26n.pt"').replace('profiles=[(640,False),(320,False)]+([(320,True),(256,True)] if device==0 else [])','profiles=[(320,False),(640,False)]+([(320,True),(640,True)] if device==0 else [])');p.write_text(s)
p=Path('mang_chung/tests/test_fcw_screen.py');s=p.read_text(encoding='utf-8');s=s.replace('    def test_invalid(self):','''    def test_vga_and_aspect(self):
        im=np.full((480,640,3),127,np.uint8)
        points=[[0,0],[1,0],[1,1],[0,1]]
        self.assertEqual(rectify(im,points,'4:3').shape,(480,640,3))
        wide=rectify(im,points,'16:9')
        self.assertEqual(wide.shape,(360,640,3))
        self.assertTrue(np.all(wide == 127))

    def test_invalid(self):''');p.write_text(s,encoding='utf-8')
# Prevent profile editing script from silently undoing dynamic sizing.
p=Path('firmware/ESP_S3_CAMERA/scripts/set_camera_profile.py');s=p.read_text();start=s.index('    width,height=');end=s.index('\n\n\nif __name__',start);s=s[:start]+'''    print(json.dumps({'cpu_mhz':args.cpu,'tcp_send_buffer_bytes':args.send_buffer,
                      'camera_profile':'dynamic; select through authenticated HTTPS API'}))'''+s[end:];p.write_text(s)
Path('luu_tru/saoluu/dynamic_camera_20261209_203201/.gitignore').write_text('*\n')
