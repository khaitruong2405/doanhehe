# Unified ADAS Tools (LDW, FCW, LKA) & Performance Logging — 2026-12-07

## 1. Mục tiêu thay đổi
- Chuẩn hóa cấu trúc `1_bat_tool/` theo 4 chức năng độc lập: AEB (trên STM32), Tool 1 (`01_LDW.bat` / `tool01_ldw`), Tool 2 (`02_FCW.bat` / `tool02_fcw`), Tool 3 (`03_LKA.bat` / `tool03_lka`).
- Loại bỏ thư mục lồng nhau `1_bat_tool/1_bat_tool/` và các launcher cũ (`01_HIEU_CHINH_VA_DAY_LAI.bat`, `02_NHAN_DIEN_YOLO.bat`, `03_GIAM_SAT_TICH_HOP.bat`, `04_MURTAZA_LANE.bat`).
- Bổ sung công cụ đo hiệu năng & ghi log CSV dùng chung (`1_bat_tool/adas_core/perf_logger.py`).

## 2. File và module liên quan
- `1_bat_tool/01_LDW.bat`, `1_bat_tool/02_FCW.bat`, `1_bat_tool/03_LKA.bat`
- `1_bat_tool/tool01_ldw/main.py`
- `1_bat_tool/tool02_fcw/main.py` + `1_bat_tool/tool02_fcw/model/autonomous_vehicle.pt`
- `1_bat_tool/tool03_lka/main.py`
- `1_bat_tool/adas_core/perf_logger.py`
- `1_bat_tool/tests/test_tools_isolation.py`
- `.github/workflows/adas-aeb-host.yml`

## 3. Cơ chế an toàn & cô lập
- `tool_launcher.py` sử dụng `msvcrt.locking` trên `data_chay/exclusive_tool.lock` để đảm bảo chỉ một Tool chạy trên laptop tại một thời điểm.
- Tool 1 (LDW) và Tool 2 (FCW) không gửi lệnh PWM hay phanh; khi đóng Tool sẽ gửi trạng thái `CLEAR` tới ESP32-CYD và giải phóng camera/YOLO/VRAM.
- Tool 3 (LKA) chỉ hỗ trợ hiệu chỉnh lái khi ở chế độ `MANUAL`, giữ nguyên quyền ưu tiên AEB trên STM32.

## 4. Kết quả kiểm thử phần mềm
- Đã chạy `py -3.11 -m unittest tests.test_tools_isolation tests.test_cyd_protocol -v`: **10/10 test PASS** (bao gồm mock CYD HTTP cho `/api/voice`, `/api/adas/fcw`, `/api/car/assist_trim` với `X-ADAS-Key` và `generation`).
- Đã bổ sung workflow GitHub Actions `.github/workflows/adas-tools-python.yml` chạy tự động trên nhánh `refactor/ldw-fcw-lka-20261207`.
- Lưu ý: Đây là kết quả kiểm thử phần mềm trên máy tính; nghiệm thu phần cứng trên xe thật và sa hình cần thực hiện trực tiếp sau khi nạp firmware và cấu hình Wi-Fi/IP.
