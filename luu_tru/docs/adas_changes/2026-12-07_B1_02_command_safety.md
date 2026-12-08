# ADAS 2026-12-07 — B1.2: STOP, phân loại radar và PWM AUTO

## Thay đổi
- STM32: STOP/M:STOP gọi Motor_EmergencyStop ngay, xóa user_pair/requested_pair và đưa bốn IN về LOW; giữ nguyên lệnh UART.
- CYD: RADAR không có mẫu đo và có 999/ngoài miền hợp lệ không được coi là clear; chỉ cả ba 401 mới là clear. Nếu còn vật cản đo được, vẫn báo khoảng cách gần nhất và giữ các kênh lỗi riêng.
- CYD: gửi l/r mới đọc sau khi lấy TX lock thay vì snapshot left/right cũ.
- Không đổi UI, GPIO, API, ngưỡng 12/22 cm hoặc watchdog.

## Kiểm tra tĩnh
Đối chiếu vị trí thay thế với B1.1. Các tình huống cần chạy test: 401/401/401 -> clear; 999/401/401 -> unknown; 999/40/20 -> 20 cm, không clear; STOP khi đang chạy -> 0/0; AUTO pair thay đổi trước TX -> lấy pair mới. Chưa build hoặc chạy trên xe.

## Giới hạn
Chưa giải quyết toàn bộ race giữa STOP và lệnh mới, chưa bổ sung latch/rearm, chưa thay đổi fail-safe MANUAL hoặc quyền AUTO. DIST và RADAR có thể khác nhau về dữ liệu tổng hợp; cần kiểm tra thêm đồng bộ telemetry. Không chứng nhận an toàn. Nhánh thử nghiệm, main giữ nguyên.
