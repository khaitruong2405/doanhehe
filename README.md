# Đồ án ADAS

Hệ thống gồm ba Tool trên laptop và ba firmware: STM32 ADAS, ESP32-CYD, ESP32-S3 + OV2640.

## Cấu trúc

```text
chat_lol/
├── 1_bat_tool/   # Mở Wi-Fi, Audio, LDW, FCW, LKA
├── ung_dung/     # LDW/, FCW/, LKA/
├── mang_chung/   # Package dùng chung, cấu hình kết nối và tests
├── firmware/    # ADAS/, ESP32_CYD/, ESP_S3_CAMERA/
├── data_chay/    # Cấu hình vận hành, số đo, video, ảnh và dữ liệu tạm
├── tai_lieu/     # Hướng dẫn và kết quả kiểm thử
└── luu_tru/      # Bản nguồn rời, script một lần và sao lưu flash
```

## Chạy trên Windows

1. Mở `1_bat_tool/00_WIFI.bat` để cấu hình/kiểm tra kết nối hiện có.
2. Chạy một trong `01_LDW.bat`, `02_FCW.bat`, `03_LKA.bat`. Launcher giữ khóa để chỉ một Tool hoạt động.
3. `00_AUDIO.bat` nhận địa chỉ CYD làm tham số hoặc hỏi khi khởi chạy.

Các BAT dùng chung `_python.bat`: ưu tiên `ADAS_PYTHON`, sau đó `.venv`, Python 3.11 qua `py`, cuối cùng `python` trên PATH. Không tự cài Python hoặc tải dependency. Máy kiểm thử hiện dùng Python 3.14; Python 3.11 chưa được đăng ký với launcher.

Dependency của Tool: `numpy`, `opencv-python`, `Pillow`, `psutil`; FCW cần thêm `torch`, `ultralytics`. Dùng phiên bản tương thích với Python/máy hiện có; kết quả kiểm thử xem [báo cáo sắp xếp](tai_lieu/kiem_thu/SAP_XEP_THU_MUC.md).

## Cấu hình và dữ liệu

- `mang_chung/config/`: cấu hình kết nối; `private/`, `*.local.json` và Wi-Fi bootstrap không commit.
- `mang_chung/cau_hinh/`: bản cấu hình chung được giữ nguyên.
- `data_chay/cau_hinh/LDW/`: ROI đã dùng bởi giao diện Tool 1. Không tự lấy BEV của Tool 3 thay cho BEV còn thiếu.
- `data_chay/cau_hinh/LKA/`: bản hiệu chỉnh BEV/mask của Tool 3, giữ nội dung trước sắp xếp.
- `data_chay/cau_hinh/`: Murtaza, phối cảnh FCW và cấu hình thử nghiệm.
- `data_chay/ket_qua/<TOOL>/`: CSV đo hiệu năng; `logs/` cho log chung.
- `data_chay/du_lieu_kiem_thu/`: bằng chứng thực nghiệm. `quan_sat_cu/` là dữ liệu trước đây nằm trong mã dùng chung.
- `data_chay/tam/`: khóa tiến trình và camera cache, không commit.

Đường dẫn được định nghĩa tại `mang_chung/adas_core/paths.py`, độc lập với thư mục làm việc. Giữ tên package `adas_core`, `hieu_chinh_va_day_lai`, `tool02_lo_trinh` trong đợt sắp xếp này để tránh đổi hàng loạt import và thuật toán. Chỉ ba module trong `ung_dung/` là điểm mở Tool chính thức.

## Kiểm thử và build

```powershell
.\1_bat_tool\_python.bat -B -m unittest discover -s mang_chung/tests -v
.\firmware\ESP_S3_CAMERA\scripts\idf.ps1 -Action build
.\firmware\ESP32_CYD\scripts\idf.ps1 -Action build
python firmware/ADAS/tests/aeb_host_20261207/build_stm32.py --ttc 0
```

Build không nạp thiết bị. Giữ `firmware/ADAS/Debug/objects.list`: script build STM32 hiện dùng danh sách này. Giữ `.tools` của camera vì CYD cũng dùng môi trường đó. Các thư mục build đang dùng là `build_dynamic_profile` (camera), `build_watchdog_fix` (CYD).

Xem [hướng dẫn đường dẫn](tai_lieu/huong_dan/DUONG_DAN.md) và [báo cáo kiểm thử](tai_lieu/kiem_thu/SAP_XEP_THU_MUC.md).

## Vị trí sao lưu

- Snapshot trước sắp xếp: `luu_tru/sao_luu_ma/truoc_sap_xep_20261210_151616`.
- Năm build cũ: `luu_tru/build_cu`; xem [mục lục](luu_tru/build_cu/README.md).
- Bản lưu đã chuyển từ C về D và đối chiếu checksum. Không thay đổi vị trí build hiện tại trong `firmware`.
