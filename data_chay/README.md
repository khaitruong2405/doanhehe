# Dữ liệu ADAS

- anh_mau_yolo/: ảnh mẫu.
- video_mau/: video thử nghiệm.
- du_lieu_kiem_thu/: dữ liệu thực nghiệm.
- ket_qua/: CSV và benchmark.
- cau_hinh/: cấu hình chạy (murtaza_cfg.json, pipeline_c_test_cfg.json); cau_hinh/tool/: ba cấu hình ROI/BEV/mask trước đây nằm ở mã nguồn. Giữ riêng để không ghi đè bộ cấu hình khác nội dung.
- mo_hinh/: autonomous_vehicle.pt (một bản trọng số dùng chung).
- yolo_dataset/: dataset huấn luyện.

Cache và lock phát sinh khi chạy không theo dõi Git. fcw_screen.local.json vẫn giữ đường dẫn cũ trong data_chay. Sao lưu hiệu chỉnh trên máy trước khi pull.
