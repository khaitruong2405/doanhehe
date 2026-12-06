# Kiểm tra FPS S3 — 11/11/2026

## Trạng thái

**Lượt cuối đã đạt.** Giữ VGA **640×480, quality 10, CPU 240 MHz, TCP send buffer 16 KiB**, XCLK 20 MHz và hai framebuffer. Laptop/hotspot cùng 2,4 GHz kênh 5 trong lượt xác nhận. Đã thử mất mạng và khôi phục, để lại web/AI hoạt động.

## Thiết bị, phương pháp và phạm vi

- Xác nhận COM6 là ESP32-S3 revision 0.2, PSRAM 8 MB; `/health` xác nhận OV2640/ESP-IDF. Chỉ nạp phân vùng ứng dụng tại `0x10000`, không ghi CYD/STM32, bootloader hoặc bảng phân vùng.
- Sao lưu source/config và toàn bộ 16 MB flash trước thay đổi, SHA-256 lưu kèm. Esptool `verify_flash` đối chiếu toàn bộ với thiết bị và báo digest matched. App/bootloader/partition binary cũ cũng khớp byte với bản đọc flash.
- Giữ quality 10, XCLK 20 MHz, hai framebuffer PSRAM, `CAMERA_GRAB_LATEST`, TCP_NODELAY, Wi-Fi power-save off và lựa chọn AMPDU TX cũ. Không đổi mô hình YOLO26n, input 416, confidence 0,4 hoặc thuật toán OpenCV.
- Công cụ `scripts/benchmark_stream.py` nhận `/video.mjpg` từ web; web vẫn là kết nối MJPEG duy nhất tới S3. Đếm khung nhận, khoảng cách khung và bộ đếm web; không tạo/lặp khung. JPEG hash trùng chỉ là chẩn đoán, không dùng nó để suy ra FPS ở cảnh tĩnh.
- `/health` được lấy mẫu khoảng mỗi giây: thời gian lấy framebuffer/gửi, lỗi, RSSI/kênh, heap, uptime. `capture_ms` là thời gian lấy framebuffer, không phải thời gian phơi sáng; các trường health lấy mẫu không tạo thành timing chính xác từng khung. Tuổi khung không phải độ trễ toàn tuyến.
- Các lượt AI on gia hạn SSE OpenCV để cả YOLO và OpenCV hoạt động; FPS AI đếm kết quả hoàn tất riêng. Không yêu cầu tạo JPEG AI nếu không có người xem luồng đó.
- Các lượt đầu dùng warm-up 5 giây; từ QVGA trở đi tăng lên 30 giây để tách khởi động khỏi steady-state. Giữ lại cả kết quả chưa đạt, không ghi đè bằng kết quả thử sau.

## Tiêu chí

Trung bình khung nhận >=25 FPS, p95 khoảng cách <=100 ms, không khoảng ngắt >1 giây, không reset/lỗi lấy khung hoặc lỗi luồng. Với firmware có chẩn đoán RAM nội, mức trống quan sát không dưới 32 KiB. Profile chấp nhận ở 3 phút vẫn cần xác nhận 10 phút cùng AI.

## Các lượt đã hoàn tất

Các số bên dưới là phép đo thực, không phải FPS suy ra từ cấu hình. `off/on` là trạng thái AI trong lúc đo.

| Cấu hình | Mạng laptop / hotspot | Thời gian | FPS nhận | p95 ms | Ngắt dài nhất ms | FPS AI | Đạt |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| VGA, CPU160, TCP5760, AI off | 5 GHz / 2,4 GHz | 180 s | 6,227 | 478,786 | 2140,748 | — | Không |
| VGA, CPU160, TCP5760, AI on | 5 GHz / 2,4 GHz | 180 s | 22,703 | 78,630 | 2792,502 | 13,931 | Không |
| VGA, CPU240, TCP5760, AI off | 5 GHz / 2,4 GHz | 180 s | 24,496 | 72,336 | 698,349 | — | Không: FPS <25 |
| VGA, CPU240, TCP16384, AI off | 5 GHz / 2,4 GHz | 180 s | 25,008 | 75,635 | 174,462 | — | Có, 3 phút |
| VGA, CPU240, TCP16384, AI on | 5 GHz / 2,4 GHz | 600 s | 24,946 | 69,868 | 1288,560 | 12,641 | Không |
| QVGA, CPU240, TCP16384, AI off | 5 GHz / 2,4 GHz | 180 s | 47,812 | 54,806 | 1230,371 | — | Không: ngắt >1 s |
| VGA, CPU240, TCP16384, AI off | 2,4 GHz / 2,4 GHz, cùng kênh 5 | 180 s | 25,009 | 51,990 | 150,250 | — | Có, 3 phút |
| **VGA, CPU240, TCP16384, AI on** | **2,4 GHz / 2,4 GHz, cùng kênh 5** | **600 s** | **25,004** | **52,246** | **114,228** | **10,697** | **Có, chọn** |

Lượt cuối nhận 15.003 JPEG trong 600,022 giây; bộ đếm web tương ứng 25,003 FPS. Không lỗi luồng/lấy khung, không reset; heap nội thấp nhất quan sát 169.731 byte. AI có kết quả mới ở 551/551 mẫu trạng thái. Đây là số đo trong điều kiện thử, không bảo đảm cho mọi router, tải laptop hoặc cảnh quay. Chưa đạt 30 FPS ở VGA trong cấu hình giữ XCLK 20 MHz. QVGA đạt FPS trung bình cao hơn nhưng không đạt tiêu chí ngắt khung ở mạng thử ban đầu, nên không chọn làm mặc định.

Khoảng ngắt lớn của lượt VGA 600 s xảy ra ở giây 1,21–2,498 sau bắt đầu đo; các khoảng còn lại lớn nhất khoảng 165 ms. Lượt QVGA có ngắt ở giây 132,17–133,40 dù đã warm-up 30 s, nên tăng FPS tức thời không đồng nghĩa hết giật.

### Lượt mạng riêng

Trong ma trận firmware đầu tiên, giữ nguyên laptop 5 GHz kênh 136 và hotspot 2,4 GHz kênh 11. Sau khi kết thúc ma trận này, kết nối laptop sang BSSID 2,4 GHz của cùng profile Wi-Fi đã có; không đọc/đổi mật khẩu, không sửa profile hoặc driver vĩnh viễn. Xác nhận bằng Windows và `/health`: laptop và hotspot cùng kênh 5.

Hai lượt VGA trước/sau chuyển băng dùng **cùng binary ứng dụng**, đã đối chiếu SHA-256/byte. Tuy nhiên warm-up và thời điểm video khác nhau; không suy ra toàn bộ mức tăng chỉ do CPU, TCP hoặc băng tần. Đặc biệt không dùng baseline 6,227 FPS để quảng cáo tăng gấp nhiều lần chỉ do một thay đổi firmware.

Lựa chọn BSSID 2,4 GHz là thay đổi phiên kết nối, không sửa profile/driver vĩnh viễn. Nếu Windows tự chọn lại 5 GHz sau khởi động/đổi Wi-Fi, cần kiểm tra lại điều kiện truyền. Defaults flash mode được đồng bộ DIO để khớp sdkconfig/binary đã đo; không đổi flash mode đang chạy trên bo.

### Kết nối lại và kiểm tra phần mềm

Sau lượt FPS liên tục, chủ động dừng riêng hotspot ADAS_CAM; xác nhận hotspot Off và camera offline, sau đó yêu cầu bật lại bằng API hiện có. Camera, YOLO và OpenCV trả kết quả mới sau khoảng **17,61 giây**; giữ nguyên tên/mật khẩu hotspot. Đây là ngắt có chủ ý, không cộng vào số liệu 600 giây. Chi tiết `build/fps-validation/reconnect-check.json`.

**17 kiểm tra đạt**: 4 kiểm tra cấu hình Wi-Fi/không ghi đè cấu hình hợp lệ và 13 kiểm tra backend/gateway, gồm JPEG split, lỗi GPU không mất video gốc, dữ liệu hết hạn, SSE metadata, Origin, địa chỉ camera và pairing gateway. Các profile native ESP-IDF đều build thành công, app vừa phân vùng, esptool xác minh hash sau nạp. Không cài/đổi thư viện AI trong bước này.

Kiểm tra giải mã đầy đủ **76 JPEG** đã lưu: 70 ảnh đúng 640×480 và 6 ảnh đúng 320×240, không lỗi giải mã. Build cuối giữ binary ứng dụng khớp byte với bản đã đo/nạp. Đối chiếu hash cho thấy cấu hình AI, `wifi_station.c`, `app_main.c` và chân camera không thay đổi. Trạng thái sau khôi phục: hotspot On, camera 640×480 trả khung mới, laptop/AP cùng kênh 5 và AI running/fresh.

Hồ sơ cấu hình cuối/checksum và tổng hợp số đo: `build/fps-validation/selected-profile.json`, `summary.json`, `preservation-check.json`, `jpeg-integrity.json`, `final-live.json`. Không nạp binary khác sau khi nghiệm thu.

## Chất lượng và AI

`build/fps-validation/quality/` có ảnh cảm biến VGA/QVGA và một cặp **cùng khung** VGA -> giảm kích thước 320×240, phóng lại 2× để đối chiếu chi tiết. Ảnh giảm kích thước là mô phỏng riêng tác động độ phân giải, không tương đương hoàn toàn JPEG quality của cảm biến và không dùng để đo FPS phần cứng.

Chạy YOLO/OpenCV nguyên cấu hình trên ba mẫu này không trả đối tượng được hỗ trợ và không đủ cặp vạch. Các mẫu có xe nhỏ/mờ, vùng màn hình và bàn phím; không có ground truth nên không thể coi số đối tượng/độ tin cậy là đánh giá accuracy. QVGA giảm chi tiết phục vụ đối tượng/vạch xa; không coi FPS cao hơn là nhận diện tốt hơn.

## API và công cụ

Giữ nguyên endpoint và kiến trúc Wi-Fi + UART. `/health` bổ sung `cpu_mhz`, `tcp_send_buffer_bytes`, `internal_heap_bytes`, `internal_heap_min_bytes` để xác nhận profile và RAM; các trường cũ giữ nguyên.

- `scripts/set_camera_profile.py`: chọn CPU 160/240, TCP5760/16384 và VGA/QVGA, sau đó cần build/nạp riêng.
- `scripts/benchmark_stream.py`: đo phần cứng qua web, có tùy chọn bật/tắt AI và warm-up; không xuất mật khẩu từ `/api/status`.
- `scripts/backup_flash.py`: đọc flash theo khối có thử lại, xác minh với thiết bị và lưu SHA-256. Bản sao flash chứa thông tin Wi-Fi, giữ riêng và không đưa vào báo cáo/mã nguồn chia sẻ.

Toàn bộ JSON, JPEG và ảnh đối chiếu nằm trong `build/fps-validation/` (thư mục sinh, không phục vụ công khai qua web). SDKconfig/binary từng bước nằm trong `backups/fps-20261111/`.

## Khôi phục bản gốc

Thoát serial monitor bằng Ctrl+] nếu đang mở. Xác nhận COM6 vẫn là đúng S3. Từ thư mục `ESP_S3_CAMERA`, dùng môi trường ESP-IDF hiện có:

```powershell
& '.\.tools\python_env\idf5.5_py3.11_env\Scripts\python.exe' -m esptool --chip esp32s3 --port COM6 --baud 921600 --before usb_reset --after hard_reset write_flash --flash_mode dio --flash_size 16MB --flash_freq 80m 0x10000 'backups\fps-20261111\adas_s3_camera.bin'
```

Binary này đã đối chiếu khớp ứng dụng gốc trong flash. Không cần xóa toàn bộ flash/NVS. Muốn source/build lần sau cũng trở lại đúng cấu hình cũ, lưu các chỉnh sửa mới trước rồi chép lại `sdkconfig`, `sdkconfig.defaults`, `main/camera_capture.c`, `main/camera_http.c`, `include/camera_capture.h` từ bản sao tương ứng trong `backups/fps-20261111/`, sau đó build lại. Giữ nguyên file Wi-Fi local.
