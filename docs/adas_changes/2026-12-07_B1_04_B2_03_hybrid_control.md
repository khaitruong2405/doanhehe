# B1.4 / B2.3 — Củng cố quyền điều khiển và Hybrid TTC (2026-12-07)

- Thời hạn mẫu ứng viên: giữa 300 ms, bên 400 ms; áp dụng cho khoảng cách lọc, raw và TTC. Không xem đây là giới hạn đã đo. Lịch C-L-C-R giữ 70 ms.
- STOP an toàn không bị hoãn bởi sequence PWM mới; xử lý thời gian watchdog trong critical section. Tắt AEB trong AUTO dừng ngay. Giữ kết quả test đến lượt AUTO mới. Motor_SetDirect/ResumeUser không cấp quyền AUTO. RUN/GO legacy được chuẩn hóa tiến âm.
- Hybrid tùy chọn build AEB_TTC_ACTUATION=1: chỉ AUTO test, stop bổ sung nếu TTC relative hoặc TTC stationary (LUT PWM yêu cầu) <= 600 ms + tuổi mẫu. Không giảm ngưỡng distance 12 cm; SLOW 22 cm giữ nguyên. Mặc định 0 vì chưa có phép đo phanh/latency/sai số đủ để hiệu chỉnh. 600 ms là ứng viên thử nghiệm, không phải chuẩn xe thật.
- Web CYD đọc đủ body, kiểm tra PWM/mode nguyên hợp lệ; TTC JSON bổ sung phần tử thứ 5 sample_ms STM32. Giữ layout. Legacy Blynk mặc định chỉ STOP, không cấp PWM để tránh xung đột quyền Web. Không sửa Tool 1–4.
- Không có ARM GCC/ESP-IDF trong môi trường hiện tại, git clone trực tiếp không phân giải DNS; chưa build/nạp. Các thay đổi là ứng viên release, không chứng nhận an toàn. Kiểm thử host và thực nghiệm phải thực hiện trước merge.
