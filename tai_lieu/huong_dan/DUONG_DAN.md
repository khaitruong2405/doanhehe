# Đường dẫn sau sắp xếp

| Trước | Sau |
| --- | --- |
| `lwd/tool01_ldw` | `ung_dung/LDW` |
| `FCW/tool02_fcw` | `ung_dung/FCW` |
| `lka/tool03_lka` | `ung_dung/LKA` |
| `lka/hieu_chinh_va_day_lai` | `mang_chung/hieu_chinh_va_day_lai` |
| `lka/tool02_lo_trinh` | `mang_chung/tool02_lo_trinh` |
| `lka/cau_hinh` | `data_chay/cau_hinh/LDW` |
| `data_chay/murtaza_cfg.json` | `data_chay/cau_hinh/murtaza_cfg.json` |
| `data_chay/fcw_screen.local.json` | `data_chay/cau_hinh/fcw_screen.local.json` |
| `data_chay/pipeline_c_test_cfg.json` | `data_chay/cau_hinh/pipeline_c_test_cfg.json` |
| `data_chay/{FCW,LDW,LKA,AEB,RADAR,measurements_csv,logs}` | `data_chay/ket_qua/<tên cũ>` |
| `mang_chung/du_lieu_kiem_thu` | `data_chay/du_lieu_kiem_thu/quan_sat_cu` |
| Cache camera và file khóa | `data_chay/tam` |
| Mã rời/trùng ở gốc `lwd`, `FCW`, `lka` | `luu_tru/nghien_cuu_cu/<tên>/ma_roi` |
| Công cụ nghiên cứu YOLO cũ | `luu_tru/nghien_cuu_cu/FCW/nghien_cuu_yolo` |
| Backup firmware | `luu_tru/sao_luu_flash` hoặc `luu_tru/nghien_cuu_cu/firmware` |
| Báo cáo firmware | `tai_lieu/kiem_thu/<tên firmware>` |

Giữ `mang_chung/config` để CMake, TLS, Wi-Fi và token cùng đọc một vị trí. Không gộp hai ROI khác nội dung. Bản BEV/mask trước đây của Tool 3 được sao chép nguyên byte vào cấu hình LKA riêng.

Model FCW giữ nguyên `ung_dung/FCW/model/yolo26n.pt`. Model tham chiếu dùng chung nằm trong `mang_chung/hieu_chinh_va_day_lai/yolo/Model`. Không thay model, không hợp nhất model có tên khác nhau.

Không tạo package `tools` ở gốc: tên đó đang được dùng cho công cụ kết nối trong `mang_chung/tools`.

## Khôi phục

Bản sao trước sửa hiện nằm tại `D:\chat_lol\luu_tru\sao_luu_ma\truoc_sap_xep_20261210_151616`. Build cũ nằm tại `D:\chat_lol\luu_tru\build_cu`; xem `luu_tru/README.md`. Archive có mã nguồn, cấu hình riêng tư và dữ liệu, kèm manifest SHA-256 và trạng thái Git trước sửa. Giải nén sang một thư mục riêng, đối chiếu manifest rồi phục hồi theo bảng ánh xạ; không giải nén chồng mù lên cây mới.

Các tài liệu kiểm thử cũ được giữ nguyên như bằng chứng lịch sử; đường dẫn mô tả phiên bản cũ trong đó không phải hướng dẫn khởi chạy hiện tại.
