# Kết quả kết nối CYD — 10/11/2026

## Phần cứng thật

- Windows nhận USB-SERIAL CH340 tại COM10. ESP32-D0WD-V3 rev 3.1, flash 4 MB, MAC 8c:94:df:92:5b:ac.
- Đọc log boot cũ xác nhận `ADAS_CYD_GATEWAY`, ESP-IDF 5.5.0, giao diện hoạt động nhưng `GW_WIFI: SSID empty`; không dùng nhầm dự án màn hình cũ khác.
- Sao lưu đủ 4.194.304 byte trước nạp tại `backups/before-wifi-full-4MiB.bin`. SHA-256 `6bfd7d60d869cead9d520c98493a4db87ebb7b6a1711a359b3028648730bcc33`; manifest cùng thư mục.
- Build native ESP-IDF 5.5.0 thành công. Binary `build/ADAS_CYD_GATEWAY.bin` 1.107.920 byte, SHA-256 `733a6f61542f589b2aacfe2b2a24db307ec1cae345ff1e6ec1dd89e92389ea24`. Nạp COM10; esptool xác minh hash bootloader, application và partition table.
- Sau reset, tự nối ADAS_CAM 2,4 GHz kênh 5, nhận DHCP 192.168.137.209. Địa chỉ này là kết quả đo, không phải IP cố định hay điều kiện để web tìm bo.
- Log xác nhận LCD/cảm ứng và UART2 khởi tạo; Wi-Fi và HTTP hoạt động. Các file display, touch, icons, fonts, UART, state đối chiếu giống hệt nguồn gốc. Chưa đánh giá thao tác cảm ứng bằng tay sau nạp.

## Giao thức thật

`build/verification/hardware-link.json`: GET /health xác minh loại bo, firmware, MAC. Không có khóa và khóa sai đều trả 403; giá trị camera_online sai kiểu trả 400. Gói đúng trả 200, CYD báo server_online=true, camera_known=true, camera_online=false (S3 đã được rút ra). Sau 7 giây không gửi tiếp, server_online và camera_known=false, đúng hạn 6 giây. Không gửi lệnh UART.

`build/verification/web-cyd-live.json`: web đã tự phát hiện CYD từ danh sách hotspot. Bốn mẫu trong khoảng 6 giây đều gateway.online=true, bộ đếm phản hồi tăng 9→12; CYD xác nhận server_online=true và tổng cập nhật tăng 13. GPU ở waiting_camera đúng thực tế.

Chrome tại http://adas-camera.localhost:8080/#/devices: đã đọc trạng thái hiển thị thật “Gateway ESP32-CYD — Đã kết nối Wi-Fi”, địa chỉ và tuổi phản hồi cập nhật. S3 “Chờ kết nối”, STM32 “Chưa xác nhận”. Nhật ký chỉ ghi chuyển trạng thái.

## Kiểm tra tự động

- Backend 10/10: 7 kiểm tra camera/web cũ và 3 kiểm tra gateway (đúng loại bo/ghép nối, từ chối lỗi, hết hạn, không lộ token).
- Bổ sung kiểm tra HTTP không phục vụ gateway.local.json hoặc gateway_link.py: đạt.
- JavaScript 11/11, gồm nhật ký chuyển trạng thái CYD, tải lại phiên, không ghi lặp. Báo cáo `build/verification/javascript-tests.tap`.
- Không sửa mã AI/GPU, camera S3, driver Wi-Fi Windows, firewall, hosts hay firmware STM32. Bước này chỉ xác nhận Wi-Fi và trao đổi trạng thái camera, chưa truyền kết quả nhận diện AI hoặc dữ liệu điều khiển xe.

## Mã nguồn và giới hạn

Ứng dụng CYD đặt tại `ESP32_CYD`, dùng LVGL 8.3.11 cục bộ và ESP-IDF C/CMake. Web bổ sung gateway_link.py, trường gateway trong /api/status và hiển thị trạng thái/nhật ký; địa chỉ web và API cũ giữ nguyên. Sao lưu nguồn web tại `web/backups/cyd-connect-20261110-224409`.

Helper build đang dùng công cụ ESP-IDF và Python có sẵn trên máy; chưa đóng gói bộ cài cho laptop khác. Đổi mật khẩu hotspot/khóa ghép nối phải build và nạp lại CYD. STM32/UART trên web chưa được xác minh, không suy ra Online từ việc CYD có Wi-Fi.
