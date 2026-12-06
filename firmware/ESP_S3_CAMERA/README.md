# ADAS ESP32-S3 camera — ESP-IDF thuần

Firmware C cho **ESP32-S3 N16R8 + OV2640**, build bằng **ESP-IDF 5.5.x / CMake**. Dùng trong Espressif-IDE hoặc ESP-IDF terminal. Không dùng Arduino core. Header của ứng dụng nằm trong `include/`, mã `.c` nằm trong `main/`.

## Chạy toàn hệ thống

1. Chạy `../web/web.py` trên laptop: web bật hotspot **ADAS_CAM** và khởi động AI GPU.
2. Cấp nguồn cho S3 đã nạp firmware này. S3 tự nối hotspot, nhận IP DHCP và phục vụ video.
3. Mở **http://adas-camera.localhost:8080** trên laptop. Trong Cài đặt để camera tự động (IP trống).
4. Kiểm tra **Hình trực tiếp**, rồi chọn **Cảnh báo nhận diện** để xem YOLO GPU.

S3 chỉ chụp/nén/truyền JPEG. OpenCV và YOLO chạy trên laptop. Truyền ảnh nội bộ không cần Internet; laptop vẫn cần đáp ứng điều kiện bật Windows Mobile Hotspot đã ghi trong README của web.

## Cấu trúc

```text
ESP_S3_CAMERA/
├── CMakeLists.txt
├── sdkconfig.defaults          # S3, flash 16 MB, OPI PSRAM, USB console
├── partitions.csv             # Ứng dụng factory tại 0x10000
├── dependencies.lock          # Phiên bản/checksum thư viện
├── include/                   # board_pins.h và các API .h
├── main/                      # app_main.c, wifi_station.c, camera_capture.c, camera_http.c
│   ├── CMakeLists.txt
│   └── idf_component.yml
├── scripts/                   # configure_wifi.py, idf.ps1
├── tests/                     # Kiểm tra sinh cấu hình Wi-Fi
├── build/                     # File sinh: binary, log, header chứa Wi-Fi
├── .tools/                    # Python ESP-IDF riêng trên laptop hiện tại
└── backups/                   # Mã Arduino cũ giữ để đối chiếu
```

`board_pins.h` giữ sơ đồ GOOUUU / ESP32-S3-EYE đã hoạt động trên bo này. N16R8 chỉ mô tả bộ nhớ, không xác định chân camera cho mọi bo trên thị trường.

## Build / flash / monitor

Trong Espressif-IDE, import thư mục này như dự án ESP-IDF hiện có, dùng SDK **5.5.x**, target **esp32s3**, cổng **COM6**. Trong ESP-IDF terminal đã export môi trường:

```powershell
idf.py build
idf.py -p COM6 flash
idf.py -p COM6 monitor
```

Thoát monitor bằng Ctrl+]. Giữ COM6 trống trước khi flash. Firmware khởi động từ nguồn USB dù không mở monitor.

Trên laptop hiện tại có thể dùng helper:

```powershell
& 'D:\1.do_an\1do_an_an_la_chay\ESP_S3_CAMERA\scripts\idf.ps1' -Action build
& 'D:\1.do_an\1do_an_an_la_chay\ESP_S3_CAMERA\scripts\idf.ps1' -Action flash -Port COM6
& 'D:\1.do_an\1do_an_an_la_chay\ESP_S3_CAMERA\scripts\idf.ps1' -Action monitor -Port COM6
```

Helper gọi **idf.py trực tiếp**, dùng SDK/toolchain Espressif đang được cache tại `C:/Users/dat1l/.platformio/packages/` và Python riêng trong `.tools/python_env/idf5.5_py3.11_env`. Không chạy PlatformIO để build và không liên kết Arduino. Các đường dẫn này là thiết lập trên laptop hiện tại; máy khác dùng môi trường ESP-IDF 5.5.x của máy đó.

Nếu chưa có Python ESP-IDF riêng, mở terminal có Python 3.11, đặt IDF_PATH tới SDK 5.5.x, IDF_TOOLS_PATH tới `.tools` và IDF_PYTHON_ENV_PATH tới `.tools/python_env/idf5.5_py3.11_env`, rồi chạy `python "$env:IDF_PATH/tools/idf_tools.py" install-python-env --features core`. Máy mới còn cần compiler/CMake/Ninja của ESP-IDF. Driver camera được tải qua Espressif Component Manager khi build lần đầu.

## Wi-Fi và giao thức

CMake gọi `scripts/configure_wifi.py`, lấy SSID/mật khẩu từ **`../web/settings.local.json`**, sinh header vào `build/esp-idf/main/generated/`. Không sửa mật khẩu ở hai nơi và không in mật khẩu ra log. Khi cấu hình web thay đổi, build cập nhật header; phải nạp lại S3 để áp dụng. Giữ file cấu hình web để các lần Run không đổi mật khẩu.

Firmware dùng STA + DHCP, tắt power save và thử kết nối lại sau tối đa khoảng 5 giây giữa các lần thử. Cấu hình Wi-Fi lưu RAM trong lúc chạy; không ghi đè NVS cũ của bo. Web tìm camera từ client hotspot nên không cần cố định IP S3. `adas-camera.localhost` chỉ dùng trên laptop, S3 không gọi địa chỉ loopback này.

Bản đang nạp tắt AMPDU TX (`init.ampdu_tx_enable = 0`) để thử tương thích với Wi-Fi Direct AP của laptop hiện tại. Đã có video/GPU hoạt động với cấu hình này, nhưng vẫn còn gián đoạn mạng; đây không phải cam kết tốc độ hoặc cấu hình tối ưu cho mọi access point. Xem số đo thực tế trong VALIDATION.md.

| Endpoint trên S3 | Nội dung |
| --- | --- |
| Cổng 80 `/health` | JSON `firmware: camera-adas-idf-v1`, `framework: ESP-IDF`, camera_ready và số đo thực |
| Cổng 80 `/capture` | Một JPEG; 503 khi stream đang hoạt động |
| Cổng 81 `/stream` | Multipart MJPEG, từng JPEG có Content-Length |

Hai HTTP server riêng giữ `/health` phản hồi khi đang stream. Web giữ một kết nối tới S3 và chia sẻ khung mới nhất cho trình duyệt và GPU. Tránh mở luồng trực tiếp thứ hai tới S3 trong lúc web đang nhận video.

## Ảnh và chẩn đoán

Mặc định **640×480**, JPEG quality 10, XCLK 20 MHz, hai framebuffer PSRAM, `CAMERA_GRAB_LATEST`. Bản tối ưu hiện dùng **CPU 240 MHz, TCP send buffer 16 KiB**. Trả framebuffer cho driver trước khi gửi TCP để không giữ bộ đệm cảm biến khi mạng chậm. Không tạo hàng đợi ảnh cũ; không tự nâng chất lượng hiển thị hay sửa con số FPS.

`/health` và log mỗi 10 giây có số khung gửi thành công, kích thước JPEG, thời gian lấy framebuffer/gửi TCP, lỗi camera, RSSI/channel, PSRAM/heap và uptime. `/health` còn có CPU MHz, TCP send buffer và heap nội hiện tại/thấp nhất. `capture_ms` không phải thời gian phơi sáng; `send_ms` không phải độ trễ toàn tuyến. FPS camera và FPS AI trên web được đo riêng. Không cam kết FPS chỉ từ cấu hình.

Lượt xác nhận ngày 11/11/2026: **25,004 FPS camera trong 10 phút**, AI trung bình **10,697 FPS**, p95 khoảng cách khung **52,246 ms**, ngắt dài nhất **114,228 ms**. Điều kiện: laptop và hotspot cùng **2,4 GHz/kênh 5**, warm-up 30 giây trước đo. Kết nối laptop ở 5 GHz đã có các khoảng ngắt trong lượt thử; lựa chọn băng tần 2,4 GHz hiện chỉ cho phiên kết nối này, không ép driver/profile vĩnh viễn. Xem [FPS_VALIDATION.md](FPS_VALIDATION.md) để biết các lượt chưa đạt, thử QVGA, chất lượng, khôi phục và giới hạn.

Hai công cụ thử nghiệm (không cần dùng khi Run web bình thường):

```powershell
python scripts/set_camera_profile.py --cpu 240 --send-buffer 16384 --resolution VGA
python scripts/benchmark_stream.py --seconds 180 --label ten-luot-moi --ai off --expect-cpu 240 --expect-size VGA --expect-send-buffer 16384 --output build/fps-validation
```

Lệnh chọn profile chỉ sửa cấu hình/source; phải build và nạp sau đó. Chọn QVGA làm giảm chi tiết ảnh; số FPS cao hơn không chứng minh AI nhận diện tốt hơn. Benchmark cần web/camera đang hoạt động và có thể bật/tắt AI theo tham số; kết quả cũ không bị ghi đè. Flash mode trong defaults được đồng bộ về **DIO 80 MHz**, đúng cấu hình đã nạp/đo.

Khởi tạo sai camera/PSRAM sẽ hiện lỗi. Không có MQTT, Ubuntu hoặc giao tiếp CYD/STM32 trong bước kết nối camera này. Không chạy nhận diện trên S3.

## Kiểm chứng và bảo mật cấu hình

`python -m unittest discover -s tests -v` kiểm tra cấu hình Wi-Fi. Kết quả build/nạp trước đây ghi trong `VALIDATION.md`; kết quả tối ưu mới ghi trong `FPS_VALIDATION.md`. Bản sao đầy đủ **16 MB flash** đã xác minh với thiết bị và các binary/source từng bước nằm trong `backups/fps-20261111/`. Bản Arduino trước chuyển đổi và tài liệu cũ nằm trong `backups/arduino-20261110-204249/`; bản sao cũ 1 MiB đầu flash nằm trong `.pio/flash-backups/`.

`build/`, `.tools/`, `.pio/` và backups bị bỏ qua bởi .gitignore. Header sinh và firmware binary có thông tin Wi-Fi, không đưa vào mã nguồn chia sẻ.

Tham chiếu chính thức: [esp32-camera](https://components.espressif.com/components/espressif/esp32-camera/versions/2.1.9/readme), [ESP-IDF Wi-Fi station](https://github.com/espressif/esp-idf/blob/v5.5/examples/wifi/getting_started/station/main/station_example_main.c).
