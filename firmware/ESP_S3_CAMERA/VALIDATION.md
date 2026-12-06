# Kiểm chứng ESP-IDF và camera thật — 10/11/2026

## Kết quả bàn giao

Đã chuyển firmware sang ESP-IDF thuần C/CMake, build và nạp trên COM6. OV2640 và PSRAM 8 MB khởi tạo thành công; S3 tự vào hotspot ADAS_CAM, web tự tìm địa chỉ DHCP và nhận JPEG 640×480. YOLO GPU trên laptop nhận được khung thật. Camera đầy đủ đã được khôi phục sau các phép chẩn đoán; không để bản tắt camera trên bo.

Web đang chạy, có hình camera thật nhưng truyền hình **chưa ổn định dài hạn và chưa đạt 25 FPS**. Không chỉnh ngưỡng/giả FPS để báo đạt. Không sửa web.py, firmware CYD/STM32 hoặc thay kiến trúc Wi-Fi + UART trong bước này.

## Môi trường và mã nguồn

- ESP-IDF 5.5.0, GCC 14.2.0, driver esp32-camera 2.1.9 và esp_jpeg 1.3.2; có dependencies.lock/checksum.
- Dùng idf.py trực tiếp. SDK/toolchain được tái sử dụng từ cache cài sẵn; Python ESP-IDF riêng trong .tools, không dùng Arduino.
- Mã C ở main/, header ứng dụng ở include/. Wi-Fi sinh từ cấu hình web khi build, không in mật khẩu.
- Đã sao lưu mã Arduino trước chuyển đổi tại backups/arduino-20261110-204249/. Bản sao 1 MiB đầu flash trước thay đổi tại .pio/flash-backups/; không phải bản sao đầy đủ 16 MB.

## Kiểm tra đã thực hiện

| Kiểm tra | Kết quả |
| --- | --- |
| Build/link ESP-IDF | Đạt; đã sửa xung đột tên hàm với SDK bằng tiền tố adas_ |
| Nạp bootloader, partition table và app | Đạt, esptool xác minh hash các vùng ghi |
| Đồng bộ cấu hình Wi-Fi | 4/4 unit test đạt, gồm UTF-8, quote/backslash, cấu hình lỗi và cập nhật header |
| Camera thực | camera_init_error=0, OV2640, PSRAM 8.388.608 bytes, JPEG 640×480 |
| Tự tìm camera | Web ở chế độ tự động, S3 nhận http://192.168.137.4 tại lúc thử; không cố định IP trong firmware |
| Nhận hình qua web /video.mjpg | Đã nhận và lưu JPEG thực |
| Video AI /api/ai/stream | Ảnh 640×480, một img video, metadata CUDA:0/MX330, kết quả còn mới |
| Quan sát liên tục 25,449 giây | 6,61 khung nhận/giây từ chênh lệch sequence; không có mẫu offline trong khoảng này |
| Khởi động lại riêng S3 | Tự nối lại, web tự nhận hình; phép đo 12,223 giây sau reset đạt 3,03 khung/giây, mọi mẫu online |
| Chrome | Xem được raw và GPU, không thấy lỗi dashboard.js trong lần kiểm tra; đã lưu ảnh giao diện thật |

Các khoảng thử ngắn không chứng minh ổn định lâu dài. Đã quan sát mất hình sau đó, và lần kiểm tra 20 giây đầu với cấu hình tương thích cũng có một đoạn gián đoạn. Các bằng chứng thất bại vẫn giữ lại.

## Chẩn đoán mạng và giới hạn

- Cấu hình mặc định ban đầu chỉ nhận vài khung rồi timeout; một phép đo trực tiếp khi web/GPU đã dừng nhận 0 khung trong 10,17 giây.
- Tắt gộp gói AMPDU TX trong cấu hình khởi tạo Wi-Fi, sau đó đã nhận video thực và GPU hoạt động. So sánh tuần tự này không xác lập mức cải thiện cố định trên mọi mạng; hiện giữ cấu hình tương thích đã kiểm tra.
- Laptop dùng Intel Wireless-AC 9461, Wi-Fi đầu vào 5 GHz kênh 136; hotspot cho S3 ở 2,4 GHz kênh 1. Đây là yếu tố cần kiểm tra khi dùng chung radio, chưa xác minh nhân quả bằng thử mạng khác.
- Ping lúc có camera/stream: 4 gói nhận, khoảng 213–1875 ms, trung bình 714 ms.
- Bản chẩn đoán chỉ Wi-Fi, camera/DMA chưa khởi tạo: 7/8 gói nhận, 1 gói timeout; gói nhận 1–64 ms, trung bình 29 ms. Mẫu ngắn, không suy rộng thành tỷ lệ mất gói dài hạn và không quy toàn bộ lỗi cho DMA hay GPU.
- Đã khôi phục/nạp lại camera, xác nhận lại camera_initialized/camera_ready true và JPEG/GPU có dữ liệu mới. Cần so sánh laptop nhận Internet qua Ethernet hoặc Wi-Fi 2,4 GHz để đánh giá đường truyền; không tự đổi mạng trên laptop trong bước này.
- Tốc độ quan sát khoảng 3–7 FPS ở các khoảng kiểm tra; có lúc đứng hình. Ảnh thật hiện quay trong phòng tối, chưa đánh giá chất lượng nhận diện đường giao thông.

## Bằng chứng

Trong build/verification/: flash-camera-restored.log (lần nạp cuối), final-state.json, hardware-steady25.json, hardware-after-reset.json, hardware-initial.json, ping-without-camera.txt, live-camera.jpg và web-live.png. Các ảnh là camera thực, không phải ảnh mẫu lặp.

Firmware cuối: 935040 bytes. SHA-256: eeb73e03751f0fb56082abd88024b663c68cb32b818c3bce561240052f790ae8.

Các artifact build và bản sao flash có thể chứa thông tin Wi-Fi, được bỏ qua bởi .gitignore; không đưa vào bản mã nguồn công khai.


## Bổ sung: laptop chuyển sang 2,4 GHz theo lựa chọn người dùng

Đã quét mới mạng bằng Windows Native Wi-Fi và xác nhận mạng đang dùng có BSSID 2,4 GHz cùng profile đã lưu. Đã kết nối laptop vào BSSID này bằng WlanConnect; xác nhận laptop ở 2,4 GHz kênh 5. Hotspot tự chuyển theo kênh 5, S3 vẫn tự nhận địa chỉ DHCP và web/GPU có hình. Không đổi firmware hoặc cấu hình camera trong phép thử này.

Trong 30,436 giây: nhận **14,43 FPS camera**, không có mẫu camera offline. Mẫu cuối FPS AI **8,5**, kết quả AI còn mới. So với các khoảng thử trước ở 5 GHz khoảng 3–7 FPS, kết quả hiện tốt hơn, nhưng các khoảng thử là tuần tự, không phải benchmark kiểm soát hoàn toàn cảnh ảnh/tải máy. Chưa đạt 25 FPS và chưa kết luận ổn định dài hạn chỉ từ 30 giây.

Thay đổi Preferred Band qua driver bị Windows từ chối quyền quản trị; không thực hiện thay đổi đó. Kết quả thành công là lần kết nối Wi-Fi hiện tại qua BSSID 2,4 GHz, không phải chính sách ép băng tần vĩnh viễn. Windows có thể chọn lại 5 GHz ở lần kết nối khác. Không đọc, thay đổi hoặc xuất mật khẩu Wi-Fi.

Bằng chứng bổ sung: build/verification/hardware-wifi24.json và wifi24-state.json. Các số đo 3–7 FPS và các lần gián đoạn ở trên thuộc giai đoạn thử trước khi chuyển băng tần.
