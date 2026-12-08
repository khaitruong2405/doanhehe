# B2.4 — Hồ sơ AUTO Hybrid TTC và nguyên nhân phanh (2026-12-07)

Host CI lần 2 run 47789107121: 9 nhóm test x 2 cấu hình TTC OFF/ON đều PASS, Python logger py_compile PASS. Đối chiếu HTML/CSS trước/sau script không đổi.

Theo yêu cầu hoàn thiện AUTO kiểm thử AEB độc lập, nhánh thử nghiệm hiện đặt AEB_TTC_ACTUATION mặc định 1 **chỉ cho AUTO test**, không nới ngưỡng distance 12 cm, không thay thuật toán MANUAL. Baseline có thể build với -DAEB_TTC_ACTUATION=0. 600 ms vẫn là ngưỡng thử nghiệm, chưa hiệu chỉnh trên xe. Host PASS không xác nhận an toàn vật lý; không merge/nạp trước kiểm thử có kiểm soát.

UART AEBTEST mở rộng state,applied L,applied R,detail,target_pwm,hybrid. detail: 0 none; 1 distance; 2 relative TTC; 3 stationary TTC; 4 fault; 5 STOP; 6 timeout. CYD đòi frame mới đủ trường; phải cập nhật đồng bộ hai firmware. HTTP/CSV bổ sung các trường, giữ endpoint và UI layout. TTC stationary trong AUTO dùng PWM mục tiêu để khớp nhánh quyết định; MANUAL dùng PWM đã áp dụng. Thêm test stationary TTC và target telemetry. Không sửa Tool 1–4.

Hạn chế: khoảng phanh 1 cm vẫn ước tính, chưa đo latency/error, chưa kiểm tra nhiễu, vật cản lệch bên/động. Thử nghiệm giới hạn PWM 20–50%, 15 s/lượt, có STOP và người giám sát, không dùng trên đường thật. CI lần mới phải kiểm tra lại sau commit.
