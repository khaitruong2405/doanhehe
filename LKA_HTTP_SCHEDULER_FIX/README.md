# LKA HTTP Scheduler V1
## Phạm vi
Dựa trên LKA_FINAL_REVIEW.zip (28 file), không thay firmware, không thay Murtaza, Kp, ROI, Offset, TTL 300 ms, ngưỡng 800 ms, lease firmware 500 ms, AEB hoặc watchdog. Không thay cyd_sync_ui.py đã sửa trên máy.
- adas_core/service.py: lập lịch riêng các tác vụ, một worker HTTP duy nhất trong Core; giữ kiểm tra phiên, dữ liệu mới, ACK và disarm.
- adas_core/cyd_scheduler.py: module mới; status 300 ms, assist 150 ms, LDW 180 ms, observation 450 ms là chu kỳ mục tiêu; khi tải cao, voice dùng thời gian còn trống và có thể bị trì hoãn (theo dõi voice_age_ms); không bảo đảm chu kỳ nếu mạng/HTTP server chậm.
- tool02_lo_trinh/giam_sat.py: bỏ polling trực tiếp CYD ở chế độ tích hợp; đọc dữ liệu và dấu thời gian thực từ Core. Chế độ legacy giữ nguyên.
- /state bổ sung network và cyd_stamp. network.endpoints chứa RTT thực đo, count/errors/timeouts, max, P95/P99 của tối đa 256 mẫu gần nhất. Status fallback (nếu cần) được tính chung trong job status. Các mục tiêu không phải số liệu xe thật. Lỗi hiện tại được xóa sau poll thành công; last_error vẫn giữ lịch sử cùng timestamp monotonic.
- Tool 04 vẫn là client cũ; không mở cùng lúc với Tool 03.
## Cài đặt
Đóng tất cả Tool, dừng tiến trình ADAS Core của đúng project (port 38473). Giữ xe STOP.
`py -3.11 install.py D:\chat_lol --check` kiểm tra phiên bản, không ghi.
`py -3.11 install.py D:\chat_lol` cài và sao lưu. Không nạp firmware.
Chạy lại `D:\chat_lol\1_bat_tool\03_GIAM_SAT_TICH_HOP.bat`, tắt/bật LKA khi xe STOP.
## Khôi phục
Backup được in trên terminal, chứa manifest.json và file gốc theo đường dẫn tương đối. Đóng Core/Tool trước khi khôi phục, chép file gốc về đúng chỗ; chỉ xóa module mới nếu manifest liệt kê nó trong created. Không ảnh hưởng firmware.
## Kiểm thử
PASS compile các file Python đã thay đổi. PASS mô phỏng 60 giây với code Scheduler, Settings.accept và send_guidance, trim_for thật, đồng hồ giả và mock HTTP: status 203 request, assist 398, LDW 204, observation 122, không timeout; max gap status 304 ms, assist 155 ms (RTT giả lập 25 ms status/assist, 18 ms voice). PASS timeout làm disarm, hồi phục không rearm, bật lại có chủ ý, dữ liệu quá hạn gửi valid=false/trim=0.
Chưa test camera/GUI Windows, HTTP thực tế CYD, PWM vật lý. Không cam kết mạng ổn định hơn khi CYD đang nghẽn hoặc Wi-Fi yếu.
