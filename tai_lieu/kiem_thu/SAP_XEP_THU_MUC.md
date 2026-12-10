# Kết quả sắp xếp đồ án — 10/12/2026

## Đã thực hiện

- Ba Tool chuyển về `ung_dung/LDW`, `ung_dung/FCW`, `ung_dung/LKA`.
- Camera, tiện ích ảnh, giao diện và YOLO dùng chung chuyển từ `lka` sang `mang_chung`; giữ tên package để giảm thay đổi import.
- Giữ ba dự án firmware; đưa backup, mã rời, mã nghiên cứu và script một lần vào `luu_tru`.
- Gom cấu hình vận hành, kết quả đo, log và runtime; cập nhật launcher, Python imports, model, ảnh mẫu, cấu hình, ghi dữ liệu, khóa tiến trình, CI và README.
- Tên `tools` không được dùng ở gốc để tránh xung đột package kết nối Wi-Fi.
- Giữ nguyên từng bản ROI khác nhau. Sao chép nguyên byte cấu hình BEV/mask của Tool 3 sang `data_chay/cau_hinh/LKA`; không tự tạo BEV còn thiếu của LDW.
- Giữ `mang_chung/config` và cấu hình CMake/TLS hiện tại; không thay token hay chứng chỉ.
- Máy chỉ đăng ký Python 3.14, trong khi BAT cũ ép 3.11. Thêm `_python.bat` để chọn interpreter có sẵn; không cài thêm môi trường.

Bảng ánh xạ: [DUONG_DAN.md](../huong_dan/DUONG_DAN.md). Danh sách 45 file có nội dung thay đổi so với snapshot: [CSV](danh_sach_file_sua_duong_dan.csv). File chỉ chuyển vị trí được liệt kê đầy đủ trong `migration_moves.json` cạnh bản sao lưu.

## Sao lưu

Trước khi sửa mã, đã tạo và xác minh CRC/SHA-256 cho **7.799 file**:

```text
D:\chat_lol\luu_tru\sao_luu_ma\truoc_sap_xep_20261210_151616
├── workspace.zip
├── manifest.json
├── git_status_before.txt
└── migration_moves.json
```

Archive giữ trạng thái làm việc thực tế, gồm mã nguồn, thư viện trong cây nguồn, cấu hình riêng tư và dữ liệu. Loại `.git`, `.tools`, `.pio`, build và cache tái tạo được. Không khôi phục các file đã bị xóa từ trước phiên này.

Ổ D hết dung lượng khi bắt đầu nên bản sao và 5 thư mục build cũ ban đầu được lưu ở C. Sau khi ổ D được dọn, toàn bộ đã chuyển về `luu_tru/sao_luu_ma/truoc_sap_xep_20261210_151616` và `luu_tru/build_cu` trên D, đối chiếu SHA-256 cho 9.783 file (1.687.715.559 byte) trước khi bỏ bản C. Archive mã nguồn được kiểm tra lại đủ 7.799 file; bảng đối chiếu nằm tại `chuyen_tu_C_ve_D.json` cạnh archive. Các build đang dùng (`build_watchdog_fix`, `build_dynamic_profile`) và môi trường `.tools` được giữ lại. Dữ liệu `fps-validation` trong build cũ được giữ cùng thư mục lưu trữ.

Archive và build có thể chứa Wi-Fi/token/NVS: không chia sẻ công khai.

## Kiểm thử Tool

| Kiểm tra | Kết quả thực tế |
| --- | --- |
| Regression trước sửa | 66/66 đạt |
| Regression sau sửa, qua interpreter mà BAT chọn | 70/70 đạt |
| Import ba Tool từ thư mục làm việc khác | Đạt |
| Nạp trực tiếp từng file Tool, không PYTHONPATH, từ thư mục khác | Đạt |
| Giao diện LDW | Khởi tạo được, 19 widget con trực tiếp |
| Giao diện FCW | Khởi tạo được, 4 widget con trực tiếp |
| Giao diện LKA | Khởi tạo được, 4 widget con trực tiếp |
| Giao diện Wi-Fi | Khởi tạo được |
| Audio CLI `--help` | Đạt |
| FCW nạp model thật `yolo26n.pt`, suy luận ảnh đen VGA với input 320 trên CPU | Đạt; ảnh nguồn 480×640, 0 detection |
| Phân tích cú pháp Python đang hoạt động | 120 file hợp lệ, không có relative import thiếu đích |

GUI smoke dùng lớp giao diện thật nhưng chặn luồng nền và kết nối socket; không gọi callback đóng có thể phát lệnh xe. Các phép thử ảnh tổng hợp/model không phải FPS hoặc nghiệm thu camera thực tế. Chưa chạy live Wi-Fi/camera, chưa kiểm tra động cơ và chưa nạp firmware trong đợt sắp xếp.

## Build và kiểm thử firmware

| Kiểm tra | Kết quả |
| --- | --- |
| ESP32-S3 camera ESP-IDF | Build thành công |
| ESP32-CYD ESP-IDF | Build thành công; lần đầu vướng hạn chế MSYS trong sandbox, chạy lại ngoài sandbox thành công |
| STM32 ARM baseline TTC=0 | Biên dịch và liên kết thành công |
| STM32 ARM TTC=1, radar isolation=1 | Biên dịch và liên kết thành công |
| AEB C host TTC=0 và TTC=1 | Đạt |
| Radar isolation C host | Đạt |
| LKA symmetric PWM mixer C host | Đạt |

Linker STM32 có cảnh báo segment RWX trong cả hai lượt cross-build; không sửa linker/thuật toán trong đợt sắp xếp.

## Đối chiếu bảo toàn

- **2484 file firmware C/header/IOC/linker/assembly** (gồm thư viện và bản lưu trong snapshot) giữ nguyên SHA-256.
- **895 hàm Python** giữ nguyên AST; các hàm còn khác được liệt kê trong audit để đối chiếu phần đổi đường dẫn/import.
- DEFAULTS của ba Tool, FCW network/risk, bộ điều khiển LKA V6, scheduler CYD và giao thức Tool được đối chiếu giữ nguyên.
- Kiểm tra riêng AST của `detect_lanes_ldw`, `evaluate_fcw_risk`, `process_lka_lane`, `paired_lane_centers`, `fuse`: giữ nguyên.
- **Không thiếu file nào trong 7.799 file snapshot** sau khi áp dụng bảng ánh xạ. Model, cấu hình, ảnh, video và số đo vẫn được bảo toàn nội dung; những file khác nội dung nằm trong danh sách sửa đường dẫn/tài liệu.
- Các thay đổi người dùng đã có trước phiên được giữ theo snapshot; chưa tạo commit.

## Bằng chứng

- [Kết quả unittest](sap_xep_logs/tests_final_layout.log)
- [GUI smoke](sap_xep_logs/gui_smoke.json)
- [FCW model smoke](sap_xep_logs/fcw_model_smoke.log)
- [Build camera](sap_xep_logs/build_camera_after_layout.log)
- [Build CYD](sap_xep_logs/build_cyd_after_layout.log)
- [Build STM32](sap_xep_logs/build_stm32_after_layout.log)
- [Build STM32 isolation](sap_xep_logs/build_stm32_isolation_after_layout.log)
- [AEB/PWM host tests](sap_xep_logs/native_layout_checks.json)
- [Audit bảo toàn mã](sap_xep_logs/layout_preservation_audit.json)

Mã nghiên cứu cũ đã có lỗi thụt lề/import thiếu từ trước được giữ trong `luu_tru`, không đưa vào điểm khởi chạy chính thức. Báo cáo lịch sử vẫn mô tả đúng cây nguồn ở thời điểm cũ; dùng README tổng cho đường dẫn hiện tại.
