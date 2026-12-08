# LKA HTTP Keep-Alive V3
Cài trên bản LKA_HTTP_SCHEDULER_V2_WINDOWS đã cài thành công.
Tắt nguồn động cơ, đóng toàn bộ Tool ADAS và ADAS Core trước khi cài.
`py -3.11 .\LKA_HTTP_KEEPALIVE_V3\install.py D:\chat_lol`
Bộ cài kiểm tra fingerprint và sao lưu; không chỉnh firmware, UI, ROI, công thức điều khiển,
800 ms settings TTL, 300 ms frame TTL, socket timeout, lịch V2 hoặc watchdog.
Core scheduler dùng một HTTP/1.1 connection chung cho status, feature, assist, voice.
Không tự replay request khi lỗi/timeout; giữ fail-safe hiện tại.
network.http: opened/reused/completed/failed.
network.perception: queue_age_ms, compute_and_encode_ms, age_at_publish_ms.
network.trim_requested: reason, curve, offset, curve_valid, trim_ok, fresh.
7 kiểm thử local HTTP/1.1: PASS; không kiểm thử CYD thật hoặc Windows thật.
Chưa sửa pipeline ảnh; chưa chứng minh chu kỳ 150 ms hoặc LDW ổn định với RTT thực tế.
Giữ STOP khi đo, không tiếp tục nếu disarm, timeout hoặc valid mất ổn định.
