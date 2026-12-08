# ADAS — mã nguồn chính thức

Nhánh chính `main`. Ba chức năng hỗ trợ camera chạy độc lập; AEB thực thi trên STM32.

| Chức năng | Mã nguồn chính | Khởi chạy |
|---|---|---|
| LDW | [lwd/](lwd) | [01_LDW.bat](1_bat_tool/01_LDW.bat) |
| FCW | [fcw/](fcw) | [02_FCW.bat](1_bat_tool/02_FCW.bat) |
| LKA | [lka/](lka) | [03_LKA.bat](1_bat_tool/03_LKA.bat) |
| AEB | [firmware/ADAS](firmware/ADAS) | Web CYD |
| CYD | [firmware/ESP32_CYD](firmware/ESP32_CYD) | Web CYD |

- `1_bat_tool/`: chỉ launcher.
- `lwd/`, `fcw/`, `lka/`: mã chức năng.
- `mang_chung/`: module Python dùng chung, giao thức, camera, kiểm thử.
- `data_chay/`: dữ liệu, cấu hình, video, ảnh, mô hình YOLO, CSV.
- `firmware/`: firmware.
- `docs/`: tài liệu.
- `saoluu/`: lịch sử, không phải mã đang chạy.

LKA baseline đã kiểm thử theo xác nhận người dùng: 9b053df. Mixer giữ nguyên L=-(P-d), R=-(P+d). Không đổi thuật toán trong lần tổ chức thư mục này. Nghiệm thu toàn hệ thống vẫn cần dữ liệu đo thực tế.

**Trước khi cập nhật:** đóng Tool, sao lưu cấu hình cục bộ. Chuyển ba tệp hiệu chỉnh cũ từ `ma_nguon/cau_hinh/` (hoặc `1_bat_tool/cau_hinh/` trên bản cũ) sang `data_chay/cau_hinh/tool/`. Không ghi đè cấu hình đã hiệu chỉnh bằng mặc định. `murtaza_cfg.json` hiện ở `data_chay/cau_hinh/`. Nếu còn bản ở data_chay/ gốc, sao lưu và chuyển vào vị trí mới. Không dùng reset --hard với thay đổi chưa commit.

```powershell
git fetch origin
git status
git switch main
git pull --ff-only origin main
```

Xem [nhật ký sắp xếp](docs/adas_changes/2026-12-08_function_folders.md).
