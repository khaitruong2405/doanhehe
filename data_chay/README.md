# Dữ liệu chạy ADAS

```text
data_chay/
├── cau_hinh/            # Hiệu chỉnh LDW/LKA, Murtaza, FCW, mô phỏng
├── ket_qua/             # LDW, FCW, LKA, AEB, RADAR, measurements_csv, logs
├── du_lieu_kiem_thu/    # Bằng chứng thực nghiệm; giữ nguyên nội dung
├── anh_mau_yolo/
├── video/
├── yolo_dataset/
└── tam/                 # Cache camera, khóa tiến trình; không commit
```

Mọi lần ghi CSV mới của `PerfCsvLogger` vào `ket_qua/<TOOL>/`. Cấu hình hiệu chỉnh LDW và LKA tách riêng; không tự sao chép calibration giữa hai Tool. Khóa độc quyền được launcher và Wi-Fi Manager dùng chung tại `tam/exclusive_tool.lock`.

Video, ảnh, model và số đo được giữ nguyên nội dung. Không xóa dữ liệu nghiệm thu chỉ vì không được import từ mã nguồn.
