# B1.3b — Web CYD AUTO AEB độc lập (2026-12-07)

- Giữ HTML/CSS, nút AUTO và BẮT ĐẦU AUTO hiện có; đổi logic JS và thông báo trạng thái. Chọn PWM 20–50, chọn AUTO, nhấn BẮT ĐẦU AUTO. Chỉ Web START phát AEBTEST:START, không chờ Tool 02.
- Web heartbeat POST /api/car/control với aeb_keep=session ID; 150 ms, lease 500 ms; CYD gửi KEEP UART 100 ms. Không lặp START; STM32 hard limit 15 s. STOP, mất kết nối, lỗi/ACK AEB hoặc trạng thái kết thúc STM32 dừng lượt test.
- CYD đọc AEBTEST:state,applied L,R; yêu cầu telemetry mới và AEB bật có ACK trước START. Giữ RADAR và API cũ. Lane enabled bị từ chối AEB_TEST_ONLY; lane disable không có quyền điều khiển lượt AEB. Mã Tool không sửa.
- Touchscreen chọn AUTO không tự khởi hành vì chưa có PWM Web START. MANUAL được giữ; LKA không tham gia AUTO.
- Đã rà soát tĩnh; chưa build, chưa nạp, chưa test browser/HTTP/UART hoặc race. Ngưỡng TTC actuation mặc định OFF. Các timeout là ứng viên cần đo; không dùng xe ngoài khu vực thử nghiệm kiểm soát. Không chứng nhận vận hành.
