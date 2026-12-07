# BÁO CÁO CHỐT MÃ NGUỒN AEB/TTC — 07/12/2026

## Phạm vi
Nhánh adas/ttc-safety-20261207; gốc main fbbd3115a74d5c1af091da326ff6a47c5b750144. Không merge, không nạp firmware. Tool 1–4, ESP32-S3, GPIO, LCD/EEZ và bố cục HTML/CSS giữ nguyên; JavaScript điều khiển Web và thông báo AUTO thay đổi. Blynk legacy mặc định chỉ STOP; Lane enabled không có quyền AUTO. Cập nhật đồng bộ STM32/CYD mới (AEBTEST 6 trường).

## Hành vi
Web chọn PWM nguyên 20–50%, chọn AUTO rồi BẮT ĐẦU AUTO. CYD chỉ phát START một lần, STM32 tiến thẳng hai PWM âm bằng nhau. Browser KEEP 150 ms, lease 500 ms, CYD KEEP 100 ms, STM32 timeout KEEP 500 ms và giới hạn cứng 15 s. STOP, lỗi dữ liệu, tắt AEB hoặc hết hạn phải kết thúc lượt; không tự khởi hành lại. AUTO không phụ thuộc camera/LKA/Tool. MANUAL giữ mixer hiện tại và distance AEB, có latch đến STOP khi phanh hoặc lỗi dữ liệu. Không có cảm biến sau.

## Cấu hình AEB
Lịch C-L-C-R, gap tối thiểu 70 ms, chu kỳ danh định 140/280 ms. Freshness ứng viên C=300 ms, L/R=400 ms. Distance floor 12 cm, slowdown 22 cm. AUTO Hybrid mặc định AEB_TTC_ACTUATION=1 trên nhánh thử nghiệm; build =0 để đối chứng distance. TTC relative từ hai mẫu raw cùng kênh, TTC stationary từ LUT PWM thực nghiệm. Phanh bổ sung nếu TTC <=600 ms + tuổi mẫu; không giảm floor. Ngưỡng 600 ms chưa hiệu chỉnh trên xe, không phải tiêu chuẩn an toàn. Vận tốc LUT chỉ là ước lượng; cần đo phanh thật, latency và sai số. Dữ liệu 21 mẫu được lưu B2.1.

## Kiểm thử thực sự
- Host CI run 47789770761 (commit f514f5d): PASS, 10 nhóm x 2 profile; logger Python py_compile PASS. Run 47789649738 cũng PASS. Run đầu 47788826508 lỗi initializer đã sửa ở 852d8d7.
- Target CI run 47789770933, STM32 job 146528825071 PASS: ARM GCC biên dịch và link thực, TTC OFF text/data/bss=24036/120/3264 bytes; TTC ON=24320/120/3264 bytes; linker 64 KB flash/20 KB RAM. Chưa đo stack thực. Node check JS PASS. So sánh nguồn phần trước/sau script với main: giống.
- ESP32-CYD job 146528824421 tại lúc ghi: in_progress, conclusion=chưa có. Cấu hình TLS/Wi-Fi CI giả, không dùng để flash. Xem https://github.com/khaitruong2405/doanhehe/actions/runs/47789770933.
- Chưa xác minh timing phần cứng, UART/mạng thật, nhiễu cảm biến, hành vi tích hợp và khả năng tương thích Tool 3/4. Chưa phát hành production.

## Thu log
GET /api/car/status trả aeb_test_state/detail/pwm/valid, applied_left/right, aeb_ttc_actuation, ttc L/R/C [distance_cm,closing_mm_s,relative_ms,stationary_ms,sample_ms]. -1 TTC invalid, 999 distance invalid. aeb_test_detail: 1 distance, 2 relative TTC, 3 stationary TTC, 4 fault, 5 STOP, 6 timeout. Script read-only: python firmware/ADAS/tests/aeb_host_20261207/aeb_capture.py <IP_CYD> --duration 30 --out aeb.csv. Không gửi lệnh hoặc KEEP. Timestamp lặp là mẫu lặp, không phải mẫu mới.

## Nghiệm thu trước vận hành
Build cả hai firmware; chỉ nạp bản local dùng cấu hình thật; kê bánh kiểm tra chiều/PWM/STOP, mất echo từng kênh, mất Wi-Fi, tắt AEB, lane injection, latch; sau đó test trong khu vực kiểm soát có người giám sát, vật cản mềm, bắt đầu PWM 20. Đo phanh và độ trễ, so sánh Distance/TTC, hiệu chỉnh ngưỡng. Không dùng xe ngoài phạm vi thử nghiệm; không merge cho đến khi nghiệm thu. Công việc tách Tool là nhánh riêng, chưa làm trong đợt này.
