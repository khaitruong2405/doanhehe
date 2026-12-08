# ADAS — mã nguồn chính thức

Nhánh chính: `main`. Baseline chức năng đã được người dùng xác nhận kiểm thử LKA thành công: [9b053df](https://github.com/khaitruong2405/doanhehe/commit/9b053dfae2499cfbaf686b189df10da7d61ad155). Ba CI của baseline (Python, host C, target firmware) đã PASS; chưa có biên bản nghiệm thu đầy đủ hoặc CSV thực nghiệm đính kèm.

## Chạy chương trình

| Chức năng | Điểm khởi chạy / mã nguồn |
|---|---|
| Tool 1 — LDW | [01_LDW.bat](1_bat_tool/01_LDW.bat) → [tool01_ldw](ma_nguon/tool01_ldw) |
| Tool 2 — FCW | [02_FCW.bat](1_bat_tool/02_FCW.bat) → [tool02_fcw](ma_nguon/tool02_fcw) |
| Tool 3 — LKA | [03_LKA.bat](1_bat_tool/03_LKA.bat) → [tool03_lka](ma_nguon/tool03_lka) |
| AEB | [STM32 motor_control.c](firmware/ADAS/Core/Src/motor_control.c), [radar.c](firmware/ADAS/Core/Src/radar.c) |
| Wi-Fi | [00_WIFI.bat](1_bat_tool/00_WIFI.bat) |
| Audio | [00_AUDIO.bat](1_bat_tool/00_AUDIO.bat) |
| ESP32 CYD | [firmware/ESP32_CYD](firmware/ESP32_CYD) |
| STM32 | [firmware/ADAS](firmware/ADAS) |

Các Tool 1–3 chạy độc lập, launcher chỉ cho phép một Tool hoạt động tại một thời điểm. AEB thực thi trên firmware; không phải một launcher Python thứ tư trong baseline này.

## Cấu trúc

- `1_bat_tool/`: chỉ chứa 5 launcher BAT và hướng dẫn.
- `ma_nguon/`: mã Python, cấu hình hiệu chỉnh, module hỗ trợ, nghiên cứu và kiểm thử. Các module lịch sử chưa rà soát đầy đủ phụ thuộc được giữ lại.
- `firmware/`: firmware và kiểm thử phần cứng.
- `mang_chung/`: công cụ dùng chung, cấu hình cục bộ theo hướng dẫn; không commit khóa riêng hoặc mật khẩu.
- `data_chay/`: ảnh mẫu, video mẫu, dataset, dữ liệu kiểm thử, `ket_qua/` CSV và `cau_hinh/` cấu hình chạy. Cache và lock sinh tự động không theo dõi bằng Git.
- `docs/adas_changes/`: nhật ký thay đổi ngày 07–08/12/2026.
- `saoluu/legacy_root_20261208/`: các bộ vá cũ và bản radar tham khảo đã chuyển nguyên cây Git vào lưu trữ. Không chạy bộ cài cũ lên baseline này.
- `lka/`, `lwd/`: module lịch sử ở gốc, tạm giữ nguyên đường dẫn vì chưa hoàn tất kiểm tra toàn bộ phụ thuộc.

## LKA

Bù đối xứng theo đúng quy ước kênh CYD cũ: L=-(P-d), R=-(P+d), d giới hạn bởi min(15,P,100-P). P=25, d=6 → M:-19,-31. Giữ STOP, HOLD, watchdog và AEB. Xem [tài liệu sửa chiều](docs/adas_changes/2026-12-08_lka_mixer_polarity.md).

## Đồng bộ

**Sao lưu cấu hình hiệu chỉnh cục bộ trước khi cập nhật:** `1_bat_tool/cau_hinh/` chuyển sang `ma_nguon/cau_hinh/`; `data_chay/murtaza_cfg.json` và `data_chay/pipeline_c_test_cfg.json` chuyển vào `data_chay/cau_hinh/`. Không ghi đè cấu hình đã hiệu chỉnh bằng mặc định. Đóng Tool trước khi cập nhật. Xem [nhật ký tổ chức thư mục](docs/adas_changes/2026-12-08_launcher_data_layout.md).

```powershell
git fetch origin
git status
git switch main
git pull --ff-only origin main
```

Không dùng reset --hard nếu có dữ liệu chưa commit. Nếu switch bị chặn, lưu thay đổi cục bộ trước. Các bản backup vẫn tồn tại trên GitHub.
