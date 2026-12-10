# ESP_S3_CAMERA

Firmware ESP-IDF 5.5.x; mã ứng dụng trong `main/`, header trong `include/`. Thư mục dự án và mã C/header giữ nguyên sau sắp xếp.

Build từ thư mục gốc:

```powershell
.\firmware\ESP_S3_CAMERA\scripts\idf.ps1 -Action build
```

Cấu hình mạng/TLS lấy từ `mang_chung/config` ở gốc dự án. Không dùng đường dẫn `../web` trong tài liệu phiên bản cũ. Không đưa token, khóa riêng hoặc firmware chứa cấu hình riêng tư lên Git.

Báo cáo lịch sử: [tai_lieu/kiem_thu/ESP_S3_CAMERA](../../tai_lieu/kiem_thu/ESP_S3_CAMERA). Hướng dẫn hiện tại: [README tổng](../../README.md).

Lệnh build không nạp bo. Muốn nạp phải chọn đúng cổng serial và đảm bảo xe ở trạng thái an toàn. Môi trường `.tools` của camera vẫn được CYD sử dụng; không xóa.
