# B2.2 — TTC telemetry và bảo vệ phiên AUTO (2026-12-07)

- STM32 gửi TTC:index,sample_ms,distance_cm,closing_mm_s,relative_ms,stationary_ms mỗi 100 ms trong AUTO, index 0 LEFT / 1 RIGHT / 2 CENTER. UINT32_MAX không có ước lượng.
- CYD nhận và công bố tại GET /api/car/status: aeb_test_state, applied_left, applied_right, ttc. Mỗi dòng ttc là [distance_cm,closing_mm_s,relative_ms,stationary_ms], theo L/R/C, -1 TTC không hợp lệ. RX age >350 ms trả dữ liệu không hợp lệ. Chưa bù tuổi mẫu cảm biến trong JSON, UART có thể lặp mẫu; dùng sample_ms UART khi phân tích thời gian. Không đổi UI layout hoặc API cũ.
- AUTO đang hoạt động từ chối lệnh drive khác (ngoại trừ STOP/heartbeat đúng session). Lane không có quyền AUTO.
- TTC vẫn Shadow mặc định. Có nhánh compile-time additive TTC stop, ngưỡng 600 ms chỉ minh họa; chưa hiệu chỉnh.
- Kiểm tra tĩnh định dạng UART/JSON, chưa build, chưa chạy đo băng thông và chưa xác nhận dung lượng status 2048 bytes trong trường hợp xấu nhất. Chưa có CSV logger tự động. Không nạp firmware.
