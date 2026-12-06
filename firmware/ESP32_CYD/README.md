# ESP32-CYD — kết nối laptop ADAS

ESP-IDF 5.5.0, ESP32-2432S028 (ESP32 thường, flash 4 MB), LCD ILI9341 320×240 và cảm ứng XPT2046. Mã nguồn giữ giao diện và bộ nhận UART của firmware `ADAS_CYD_GATEWAY` đã xác minh trên COM10; bản gốc nằm trong `D:/1.do_an/GITHUB_UPLOAD/esp32_cyd`. LVGL 8.3.11 có sẵn trong `components/lvgl`, kèm giấy phép.

## Chạy

1. Run `../web/web.py` trên laptop để bật hotspot hiện có.
2. Cấp điện CYD. Bo tự nối đúng SSID/mật khẩu của `../web/settings.local.json` đã nhúng khi build.
3. Web tự tìm CYD trong danh sách hotspot, kiểm tra `/health` và gửi trạng thái camera đến bo mỗi khoảng 2 giây. Không nhập IP, không cần Internet hay cổng mạng đi vào laptop. Trang web vẫn là `http://adas-camera.localhost:8080`.

Web chỉ báo CYD online sau phản hồi ghép nối hợp lệ. Quá 6 giây không có phản hồi mới chuyển offline. Trên CYD, trạng thái Server/Camera cũng hết hiệu lực sau 6 giây không có thông báo từ laptop. Khi S3 bị rút, camera hiển thị offline đúng thực tế.

Đây là bước kết nối Wi-Fi và xác nhận hai chiều, chưa truyền kết quả AI, chưa gửi lệnh điều khiển xe, chưa xác minh STM32 qua UART trên web. Các trang LCD/UART hiện có được giữ lại. UART2 giữ GPIO22 TX, GPIO27 RX, 115200 8N1.

## Cấu trúc và build native

- `main/*.c`: chương trình và module màn hình, cảm ứng, UART, Wi-Fi, HTTP.
- `include/*.h`: khai báo của ứng dụng.
- `components/lvgl`: thư viện đồ họa 8.3.11; cấu hình `components/lv_conf.h`.
- `scripts/configure_wifi.py`: tạo header bí mật trong `build/`, không in mật khẩu. Khóa ghép nối chung lưu ở `../web/gateway.local.json` (không commit).
- `scripts/idf.ps1`: gọi trực tiếp `idf.py`, dùng ESP-IDF/toolchain và Python đã có từ camera S3. Không dùng Arduino.

```powershell
.\scripts\idf.ps1 -Action build
.\scripts\idf.ps1 -Action flash -Port COM10
.\scripts\idf.ps1 -Action monitor -Port COM10
```

Mặc định helper dùng bộ công cụ hiện có ở `C:/Users/dat1l/.platformio/packages` và môi trường Python `../ESP_S3_CAMERA/.tools/python_env/idf5.5_py3.11_env`; có thể đặt `IDF_PATH` và `IDF_PYTHON_ENV_PATH` để dùng ESP-IDF cài riêng. Tên thư mục bộ công cụ không thay đổi framework: đây là C/CMake ESP-IDF native.

Wi-Fi cấu hình RAM, không ghi đè thông tin mạng trong NVS. Flash layout giữ nvs 0x9000, phy_init 0xf000, factory 0x10000. Sao lưu flash cũ lưu trong `backups/` trước lần nạp đầu. Khi đổi mật khẩu hotspot hoặc khóa ghép nối, cần build/nạp lại CYD.

## Giao thức cục bộ

- `GET /health`: device `esp32-cyd`, firmware `cyd-adas-idf-v1`, MAC, thời gian chạy; không có mật khẩu hay token.
- `POST /api/server/status`: header `X-ADAS-Key`, JSON `{"protocol":1,"camera_online":false}`; chỉ cập nhật thông tin hiển thị, không nhận lệnh UART.
- Wi-Fi chỉ hỗ trợ 2,4 GHz; AMPDU TX tắt để tương thích hotspot đang dùng.

### Radar protocol update 2026-11-18
`RADAR:<left>,<right>,<center>`: left PB15/PA8, right PB10/PB11, center PB6/PB7.
Values 2..400 are measured cm. **401 is an OUT_OF_RANGE sentinel, not a 401 cm measurement** (three consecutive completed long echoes). 999 is unknown/fault. `DIST` uses the nearest measured value, 401 if all are out of range, 999 if any channel is unknown/fault. CYD displays outside-range separately from sensor failure. Physical unplug and powered motor tests are still pending.
