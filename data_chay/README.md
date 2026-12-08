# Dữ liệu chạy

- `anh_mau_yolo/`: ảnh mẫu FCW.
- `video_mau/`: video đầu vào kiểm thử.
- `du_lieu_kiem_thu/`: dữ liệu thử nghiệm, kể cả phiên ghi LDW mới.
- `ket_qua/`: CSV kết quả và benchmark; log mới không bắt buộc commit.
- `cau_hinh/`: cấu hình dữ liệu chạy, gồm murtaza_cfg.json và pipeline_c_test_cfg.json.
- `yolo_dataset/`: dataset huấn luyện.

Cache camera và lock sinh trong lúc chạy, không quản lý bằng Git. Cấu hình local FCW hiện vẫn ở `data_chay/fcw_screen.local.json` để không mất hiệu chỉnh của người dùng. Sao lưu cấu hình cục bộ trước khi cập nhật.
