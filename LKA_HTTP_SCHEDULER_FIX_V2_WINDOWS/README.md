# LKA HTTP Scheduler Fix V2 — đúng bản LKA_CURRENT_SOURCE.zip

Chỉ thay 4 file Python và thêm 1 module. Không thay firmware, cấu hình Murtaza, thuật toán trim, ngưỡng bảo vệ 800 ms, TTL làn 300 ms, AEB hoặc watchdog.

- service.py: một network worker duy nhất của Core, không khởi chạy voice_loop riêng; xử lý ACK và trạng thái mất phiên; yêu cầu hủy Assist nếu lệnh trước có thể đã đến CYD.
- cyd_scheduler.py: ưu tiên Assist và polling trạng thái; LDW/observation dùng khoảng trống lịch. Chu kỳ mục tiêu 150/300/180/450 ms. Giữ fallback /api/car/adas nếu firmware chưa nhúng trạng thái ADAS trong /api/car/status.
- lane_support.py: kiểm tra đầy đủ phản hồi Assist, phân biệt mã HTTP.
- giam_sat.py: Tool 03 tích hợp đọc telemetry qua Core, không polling CYD lần nữa.
- cyd_sync_ui.py: đọc ack (không phải trim_reply), hiển thị DISARMED/READY/ACTIVE/BLOCKED dựa trên trạng thái thật.

## Cài đặt
Đóng mọi Tool và dừng Core (port 38473), xe ở STOP. Giải nén ZIP vào D:\chat_lol\LKA_HTTP_SCHEDULER_FIX_V2.
Chạy py -3.11 .\LKA_HTTP_SCHEDULER_FIX_V2\install.py D:\chat_lol
Có thể thêm --check để kiểm tra trước khi thay file. Bộ cài kiểm tra hash (chuẩn hóa newline/BOM), sao lưu vào saoluu, kiểm tra cú pháp, khôi phục nếu lỗi khi ghi. Không ghi đè bản khác. Không tự flash hoặc chạy động cơ.
Mở 03_GIAM_SAT_TICH_HOP.bat, khi xe STOP tắt rồi bật lại LKA. Không mở Tool 04 cùng lúc.

## Kết quả kiểm thử offline
Dùng mã Core, Settings và trim_for của bản upload; mock HTTP và đồng hồ mô phỏng, frame giả hợp lệ, RTT status/assist 25 ms và voice 20 ms.
- 60 giây mô phỏng: max poll gap 305 ms, max assist gap 155 ms, 399 request Assist, 204 status, 206 LDW, 122 observation (bao gồm 1 giây chuẩn bị trước khi bật LKA); 0 disarm.
- Curve +20, offset 0: Trim +7; ACK mock READY, xe STOP.
- Timeout: disarm, gửi yêu cầu disable nếu Assist có thể đã bật, không tự rearm sau phục hồi.
- Tắt/bật lại LKA: rearm khi đủ điều kiện.
- Fallback firmware không nhúng ADAS: kiểm thử mock PASS.
- Installer: --check, cài vào bản sao của nguồn upload, kiểm tra hash sau cài, cài lại, từ chối nguồn khác không ghi file: PASS.
- Kiểm tra cú pháp các file thay đổi: PASS.
Chưa thử CYD, Wi-Fi, Windows hoặc động cơ thật. Mock không đảm bảo độ trễ thực tế.

## Giới hạn
HTTP vẫn đồng bộ trong một scheduler (không tạo thêm socket song song); một request chậm vẫn có thể làm trễ request khác. Web CYD và client bên ngoài vẫn có thể tranh chấp tài nguyên HTTP của chip. LDW/observation có thể bị trì hoãn khi thiếu khoảng trống lịch, cần kiểm tra voice_age_ms. Nếu timeout tiếp diễn, đo RTT từng API khi xe STOP trước khi sửa firmware. Tool 04 không nằm trong gói sửa. Không tự rearm, không nâng TTL, không bỏ điều kiện tracking.


Windows installer revision: check TCP listener and ADAS Core processes through PowerShell/CIM instead of treating a 250 ms socket timeout as proof of anything. No payload changes. Close all ADAS Tools before installation. If a process remains, restart Windows and install before reopening tools.
