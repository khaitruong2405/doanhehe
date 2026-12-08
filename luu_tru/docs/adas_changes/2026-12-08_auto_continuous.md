# AUTO vận hành liên tục – 08/12/2026

Mốc nghiệm thu bất biến: 81b575df580e5085201c7ede7d33ad68fa80c048 (bản AUTO 15 s). Người dùng xác nhận thử mô hình trên sàn với vật cản tĩnh và động ở PWM 30%, xe tự dừng không va chạm. Không suy diễn nghiệm thu ô tô thật hoặc chứng nhận chạy liên tục.

Thay đổi: F103 bỏ giới hạn tổng thời gian AEB_TEST_MAX_MS; CYD bỏ giới hạn 15 s ở cả refresh lease và watchdog. Web đổi trạng thái AEB TEST thành AEB; nút BẮT ĐẦU AUTO đã đúng từ trước. Giữ START tường minh, lease trình duyệt 500 ms, CYD KEEP 100 ms, STM32 watchdog 500 ms, timeout xác nhận START 500 ms, fresh telemetry 350 ms, PWM 20–50%, STOP, khóa sau phanh/lỗi, không tự chạy lại. F103 từ chối KEEP đã hết hạn ngay cả trước Motor_Process. Giữ tên wire AEBTEST, aeb_test_* và các mã trạng thái cũ để tương thích CYD/CSV/tool; không xóa script, CSV, Isolation (mặc định OFF). Không thay đổi radar, TTC, GPIO, LKA/LDW/FCW/YOLO, Tool 1–4. AUTO vẫn là tiến thẳng do Web điều khiển, không phải LKA tự lái.

Regression hiện có đổi ca 15 s thành 60 s có KEEP, sau đó mất/KEEP muộn phải dừng và không tự chạy lại. Chưa chạy trên xe phiên bản mới; CI/build cần xác nhận. Bỏ giới hạn cứng tăng thời gian phơi nhiễm lỗi cảm biến, truyền thông, nhiệt và nguồn. Không dùng trên đường công cộng. Giữ người giám sát, STOP và ngắt nguồn độc lập; chỉ thử trên mô hình trong khu vực kiểm soát. Không coi PWM 40–50% là đã xác minh phanh trên sàn.

Cần cập nhật đồng bộ F103 và CYD, không cấp công suất motor trong khi nạp. Không ghi đè cấu hình Wi-Fi địa phương hoặc xóa NVS. Rollback dùng cả hai firmware đã lưu ở mốc nghiệm thu; không trộn firmware khi xe đang chạy.
