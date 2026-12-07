# ADAS 2026-12-07 — B1.1: Lịch kích HC-SR04

## Cơ sở
Xe có ba HC-SR04 hướng trước; mapping LEFT=0 PB15/PA8, RIGHT=1 PB10/PB11, CENTER=2 PB6/PB7. Lịch cũ L-R-C, khoảng kích tối thiểu 70 ms. PWM thực nghiệm 20–50%, vận tốc lớn nhất quan sát 0,361 m/s ở PWM 50. Quãng đường dừng khoảng 1 cm mới là ước tính.

## Thay đổi
- Lịch mới C-L-C-R, reset lịch khi bật lại radar; chu kỳ danh định C=140 ms, L/R=280 ms thay vì 210 ms. Không tăng tổng tần suất kích.
- Bản tin RADAR dùng Radar_Distance để kiểm tra tuổi mẫu, giữ thứ tự L,R,C, giữ chu kỳ truyền 100 ms.
- Không đổi GPIO, ngưỡng AEB 12/22 cm, UI, protocol hoặc thời hạn freshness 1000 ms trong bước này.

## Đánh giá
Ở 0,361 m/s, quãng đường chờ danh định kênh giữa giảm 7,58 xuống 5,05 cm; kênh bên tăng lên 10,11 cm. Đây không phải toàn bộ độ trễ AEB. Cần kiểm tra vật cản lệch bên, timeout echo, jitter và median/raw trước khi chạy xe.

## Kiểm tra
Đã đối chiếu tĩnh mapping và vị trí sửa với commit gốc fbbd3115a74d5c1af091da326ff6a47c5b750144. Chưa build, chưa đo logic analyzer, chưa nạp firmware. Không được coi là xác nhận an toàn. Nhánh thử nghiệm; main giữ nguyên.
