# Quản lý profile Wi-Fi trên Windows

## Nguyên tắc

Tool Wi-Fi tái sử dụng profile đã có cho cùng SSID thay vì tạo một tên ngẫu nhiên mỗi lần đồng bộ. Profile của kết nối hiện tại được ưu tiên và không bị ghi đè. Khi mạng chưa có profile, Tool tạo tên ổn định từ SSID; thay mật khẩu không làm phát sinh tên profile mới.

Profile WPA2-Personal và WPA3-Personal được hỗ trợ. Khi cập nhật một profile đích đang không sử dụng, Tool giữ nguyên tên, phạm vi người dùng, kiểu bảo mật và thiết lập tự động kết nối. Profile do chính sách hệ thống quản lý không bị ghi đè. SSID có phân biệt hoa thường và được đối chiếu bằng dữ liệu UTF-8.

Profile đang dùng được giữ nguyên cả thông tin đăng nhập để không làm hỏng đường quay về mạng cũ khi đồng bộ không thành công. Việc này không thay đổi quy trình thử mạng, xác nhận trên ESP32 hoặc logic điều khiển xe.

## Dọn các bản ADAS trùng

Chức năng dọn chỉ chạy khi được gọi rõ ràng; không tự xóa profile khi mở hoặc đóng Tool.

- Chỉ xem xét profile có tên đúng mẫu `ADAS-` kèm 16 ký tự hex do phiên bản cũ/mới sử dụng.
- Giữ profile đang kết nối; nếu không phải mạng hiện tại, ưu tiên profile Windows đã có cho cùng SSID.
- Chỉ xóa bản ADAS dư khi có profile tương ứng được giữ lại. Không xóa profile của mạng khác hoặc profile do chính sách quản lý.
- Sao lưu XML với khóa mã hóa và xác minh checksum trước khi xóa.
- Kiểm tra lại SSID/profile trước mỗi lần xóa; dừng nếu kết nối thay đổi. Không gọi kết nối lại hoặc ngắt Wi-Fi.
- Ghi danh sách đã xóa và lỗi vào `cleanup.json` để biết trạng thái nếu một thao tác thất bại.

Chạy từ thư mục gốc dự án, với một thư mục sao lưu mới:

```powershell
.\1_bat_tool\_python.bat -m tools.windows_wifi --cleanup-duplicates --backup-dir "luu_tru/sao_luu_ma/wifi_cleanup_YYYYMMDD_HHMMSS"
```

Không dùng lại thư mục backup cũ. Nếu cần khôi phục trên máy đã sao lưu, có thể nhập một file XML đã xuất bằng `netsh wlan add profile filename="<file.xml>" interface="Wi-Fi"`; không xuất khóa dạng rõ và không đưa các file này lên Git.

## Tài liệu API

- [WlanGetProfile](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/nf-wlanapi-wlangetprofile): đọc XML, không yêu cầu cờ lấy khóa dạng rõ.
- [WlanGetProfileList](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/nf-wlanapi-wlangetprofilelist): liệt kê profile và giải phóng bộ nhớ API sau khi sao chép thông tin.
- [WlanSetProfile](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/nf-wlanapi-wlansetprofile): giữ đúng phạm vi và chỉ cho phép overwrite với profile đã xác minh.
- [WlanDeleteProfile](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/nf-wlanapi-wlandeleteprofile): xóa theo đúng tên trên interface được chọn.
