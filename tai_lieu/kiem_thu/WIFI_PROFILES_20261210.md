# Sửa profile Wi-Fi trùng — 10/12/2026

## Thay đổi

- Thay tên profile ngẫu nhiên bằng tên ổn định theo SSID cho mạng chưa được lưu.
- Ưu tiên dùng profile đang kết nối hoặc profile Windows đã có; hỗ trợ WPA2-Personal và WPA3-Personal.
- Giữ nguyên profile/credential đang dùng. Với profile đích không hoạt động, cập nhật mật khẩu trong cùng profile và giữ phạm vi, kiểu bảo mật, chế độ tự kết nối.
- Bổ sung thao tác dọn profile ADAS dư có sao lưu mã hóa, xác minh danh tính và bảo vệ kết nối hiện tại.
- Không sửa firmware, các thuật toán LDW/FCW/LKA/AEB, giao thức UART hoặc quy trình thử/xác nhận Wi-Fi trong `wifi_manager.py`.

## Sao lưu

Mã trước sửa và 8 profile Windows đã xuất với khóa mã hóa được lưu trong:

`luu_tru/sao_luu_ma/wifi_profile_20261210_171223/`

Thư mục `profiles_before` chứa bản xuất bằng Windows; `native_cleanup` chứa bản sao có SHA-256 và nhật ký từng profile đã xóa. Các file này được Git bỏ qua. Thông tin SSID/IP thực tế chỉ giữ trong nhật ký riêng tư này.

## Kết quả kiểm thử thực tế

| Kiểm tra | Kết quả |
| --- | --- |
| Toàn bộ unittest | 92/92 đạt, gồm 22 ca mới về profile và bộ nhớ native |
| Gọi prepare với mạng đang kết nối trên Windows thật | 20 lần, cùng một profile; lệnh ghi/kết nối lại bị chặn trong kiểm thử |
| Tạo/cập nhật profile thử trên Windows thật | 20 lần, chỉ thêm một profile; không kết nối AP |
| Dọn profile thử | Đã xóa; tập profile ban đầu được khôi phục |
| Dọn profile ADAS trùng của hai SSID | Xóa 6 bản; 121 profile còn 115 |
| Profile Windows của hai SSID liên quan | Mỗi SSID còn đúng một profile |
| Kết nối trước/sau dọn | SSID, profile và IP không đổi; không gọi ngắt/kết nối lại |
| Profile không liên quan | Không xóa hoặc ghi đè |
| Mã điều khiển xe và bộ đồng bộ Wi-Fi | Không có thay đổi |

Các kiểm thử mới gồm: tên ổn định theo SSID, Unicode/XML, tái sử dụng 20 lần, giữ WPA3, giữ scope/autoconnect, không ghi đè profile hiện tại, từ chối collision/kiểu bảo mật không hỗ trợ, bảo vệ policy profile, lỗi backup/xóa, thay đổi kết nối giữa chừng và giải phóng bộ nhớ WLAN.

Đây là kiểm thử quản lý profile trên máy tính; không thực hiện đổi mạng thật giữa các ESP32 hoặc đo lại tính năng điều khiển xe. Những luồng đó được giữ nguyên.

Hướng dẫn và nguồn API: [WIFI_PROFILES.md](../huong_dan/WIFI_PROFILES.md).
