# Hệ thống hỗ trợ lái xe ADAS

**Đề tài:** Thiết kế hệ thống hỗ trợ lái xe ADAS ứng dụng cảm biến và trí tuệ nhân tạo (AI) trong giám sát và cảnh báo.

## 1. Giới thiệu

Đề tài xây dựng hệ thống hỗ trợ lái xe trên mô hình xe sa bàn bốn bánh. Hệ thống kết hợp dữ liệu từ camera và cảm biến siêu âm để nhận diện làn đường, phát hiện vật cản, cảnh báo nguy hiểm và hỗ trợ điều khiển xe.

Phần mềm trên máy tính sử dụng OpenCV để xử lý làn đường và YOLO để nhận diện đối tượng. Các vi điều khiển đảm nhiệm thu thập dữ liệu, truyền thông, hiển thị và điều khiển động cơ.

## 2. Các chức năng chính

| Chức năng | Nội dung |
| --- | --- |
| **LDW – Cảnh báo lệch làn đường** | Nhận diện biên làn đường và cảnh báo khi xe lệch khỏi vùng làn quan sát. |
| **FCW – Cảnh báo va chạm phía trước** | Kết hợp kết quả nhận diện đối tượng với dữ liệu khoảng cách để cảnh báo nguy cơ va chạm. |
| **LKA – Hỗ trợ giữ làn đường** | Xác định sai lệch tâm làn và tính toán giá trị bù lái cho xe mô hình. |
| **AEB – Phanh khẩn cấp tự động** | Thực hiện bảo vệ cục bộ trên STM32, dừng xe mô hình khi điều kiện phanh khẩn cấp được kích hoạt. |

## 3. Thành phần hệ thống

| Thành phần | Vai trò |
| --- | --- |
| **STM32F103C8T6** | Đọc cảm biến siêu âm, xử lý AEB, điều khiển động cơ và đèn tín hiệu. |
| **ESP32-CYD** | Hiển thị trạng thái, cung cấp giao diện Web điều khiển và kết nối máy tính với STM32 qua UART. |
| **ESP32-S3 N16R8 + OV2640** | Thu nhận và truyền hình ảnh qua Wi-Fi tới máy tính. |
| **Máy tính Windows** | Chạy các công cụ LDW, FCW, LKA và xử lý hình ảnh bằng OpenCV, YOLO. |

Mô hình sử dụng ba cảm biến siêu âm phía trước và mạch L298N điều khiển các nhóm động cơ DC. Máy tính trao đổi dữ liệu với các khối ESP32 qua Wi-Fi; ESP32-CYD giao tiếp với STM32 qua UART.

## 4. Cấu trúc mã nguồn

```text
chat_lol/
├── 1_bat_tool/   # Các file khởi chạy chương trình
├── ung_dung/    # Ba công cụ LDW, FCW và LKA
├── mang_chung/  # Các module và cấu hình dùng chung
├── firmware/    # Mã nguồn STM32, ESP32-CYD và ESP32-S3
├── data_chay/   # Dữ liệu hiệu chỉnh và kết quả thực nghiệm
├── tai_lieu/    # Hướng dẫn và tài liệu kiểm thử
└── luu_tru/     # Mã nguồn cũ và dữ liệu lưu trữ
```

## 5. Sử dụng phần mềm

1. Cấp nguồn cho mô hình và kết nối các thiết bị vào cùng mạng Wi-Fi.
2. Mở `1_bat_tool/00_WIFI.bat` để kiểm tra, thiết lập kết nối.
3. Mở một trong các công cụ:
   - `01_LDW.bat`: cảnh báo lệch làn đường.
   - `02_FCW.bat`: cảnh báo va chạm phía trước.
   - `03_LKA.bat`: hỗ trợ giữ làn đường.
4. Kiểm tra hình ảnh camera và thông số hiệu chỉnh trước khi thử nghiệm trên sa bàn. Đóng công cụ đang chạy trước khi chuyển sang công cụ khác.

Công cụ `00_AUDIO.bat` hỗ trợ phát cảnh báo âm thanh trên máy tính. Chức năng AEB được thực thi trực tiếp trên STM32.

Các hướng dẫn và kết quả kiểm thử được lưu trong thư mục [tai_lieu](tai_lieu/).

## 6. Thông tin đồ án

- **Đơn vị:** Học viện Công nghệ Bưu chính Viễn thông – Cơ sở tại TP. Hồ Chí Minh, Khoa Viễn thông II.
- **Ngành:** Kỹ thuật Điện tử Viễn thông.
- **Sinh viên thực hiện:** Vũ Trường Giang, Trương Quang Khải.
- **Giảng viên hướng dẫn:** TS. Mai Hồng Anh.
